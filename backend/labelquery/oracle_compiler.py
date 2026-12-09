"""
Compiles an FDALabel-style criteria tree into high-performance Oracle SQL.

Enforces a two-phase candidate isolation strategy:
1. Relational filters (summary & normalized tables like DGV_SUM_RX_SPL, SUM_SPL_ROUTE,
   SPL_PROD, SUM_SPL_GEN_PROD_ACT_INGR_UNII, SUM_SPL_RLD) and precomputed MedDRA
   occurrences (SPL_SEC_MEDDRA_LLT_OCC) evaluate inside a candidate CTE.
2. Full-text search (CONTAINS over SPL_SEC.CONTENT_XML) is driven by the CTX domain
   index and hash-joined back to the candidate set.

Join key: every detail table in DRUGLABEL keys on SPL_ID (NUMBER). SPL_GUID exists
only on the five summary rollups (DGV_SUM_RX_SPL, DGV_SUM_SPL, DGV_SUM_SPL_PROD,
SUM_SPL, SUM_SPL_GEN_PROD), so it can never appear in a join predicate against
SPL_SEC, SPL_PROD, SUM_SPL_ROUTE, SUM_SPL_RLD or the SUM_SPL_* detail tables.
It is the external identifier only, projected as SPL_ID in the result set.

Reference Standard (RS) is not offered as a criterion or result field here.
SUM_SPL_RLD_RS -- the Oracle table the old RLD/RS logic read -- gave RS results
that did not line up with what reviewers expected, and there is no other RS
source on the Oracle side to fall back to. RLD alone is matched against
SUM_SPL_RLD, a purpose-built table where a row means the SPL is a Reference
Listed Drug. Postgres keeps its own independent RLD/RS columns (populated at
import time from Orange Book data, see db_07_import_labels.py) -- this file
only speaks for the Oracle path.
"""

import re
from dashboard.services.name_matching import name_match_sql, separator_variants
from .compiler import TITLE_TO_LOINCS, COMMON_FULLTEXT_WORDS, is_common_fulltext_query
from .facets import CATEGORY_CRITERION

_PRODUCT_NAME_COLUMNS = {
    'trade': ['p.NAME'],
    'generic': ['p.NORMD_GENERIC_NAME'],
    'any': ['p.NAME', 'p.NORMD_GENERIC_NAME', 's.ACT_INGR_NAMES'],
}

_UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)
_NDC_RE = re.compile(r'^\d{4,5}-\d{3,4}(-\d{1,2})?$')
_APPL_RE = re.compile(r'^\d{3,6}$')
_UNII_RE = re.compile(r'^[0-9A-Z]{10}$')
_APPL_PREFIXES = ('ANADA', 'ANDA', 'NADA', 'BLA', 'NDA')
_PREFIXED_APPL_RE = re.compile(r'^(' + '|'.join(_APPL_PREFIXES) + r')[\s-]*(\d{3,6})$', re.I)


# The two summary rollups a query can be based on.
#
# DGV_SUM_RX_SPL is a curated subset: human labeling only. Anything else --
# animal Rx and OTC above all -- is simply absent from it, so a labelingType
# filter for those matched nothing and the search returned zero rows with no
# explanation. SUM_SPL is the raw rollup and carries everything.
#
# The substitution is *almost* a straight one -- three columns are not shared,
# and referencing one against the wrong rollup is an ORA-00904 at execute time,
# not a compile-time error we would catch here:
#
#   ACT_MOIETY_NAMES, ACT_MOIETY_UNIIS  -- SUM_SPL only
#   FORMAT_GROUP (PLR / non-PLR)        -- DGV_SUM_RX_SPL only
#
# (SUM_SPL also has MEDDRA_SUPPORTED, which this compiler does not read.)
# Every compiler that touches one of those takes ``base_table`` and degrades:
# the predicate is dropped and a warning is surfaced, rather than emitting SQL
# that Oracle rejects.
BASE_TABLE_HUMAN = 'druglabel.DGV_SUM_RX_SPL'
BASE_TABLE_ALL = 'druglabel.SUM_SPL'


class OracleQueryCompileError(ValueError):
    """Raised for a criterion the Oracle compiler cannot compile into valid SQL."""


class OracleParamBag:
    """Manages parameter names (:p1, :p2, ...) for Oracle queries."""

    def __init__(self):
        self.params = {}
        self._n = 0

    def add(self, value):
        self._n += 1
        key = f'p{self._n}'
        self.params[key] = value
        return f':{key}'


def _split_terms(text):
    if not text:
        return []
    return [t.strip() for t in re.split(r'[;,\n]', str(text)) if t.strip()]


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()] if str(value).strip() else []


def _format_contains_query(text, mode='simple'):
    """Formats text into an Oracle CONTAINS query string."""
    text = (text or '').strip()
    if not text:
        return ''

    if mode == 'advanced':
        # Advanced search mode: parse operators, exact span braces {}, wildcards
        # If user explicitly specified {span}, keep {span} intact
        tokens = re.split(r'(\{.*?\}|\b(?:AND|OR|NOT)\b|[()&|!])', text)
        out = []
        for tok in tokens:
            if not tok:
                continue
            up = tok.strip().upper()
            if up in ('AND', 'OR', 'NOT', '&', '|', '!'):
                out.append(up)
            elif tok.startswith('{') and tok.endswith('}'):
                out.append(tok)
            elif tok in '()':
                out.append(tok)
            else:
                tok_clean = tok.strip()
                if tok_clean:
                    out.append(f'{{{tok_clean}}}')
        return ' '.join(out)
    else:
        # Simple phrase mode: full span match, supporting uppercase AND, OR, NOT
        tokens = re.split(r'\b(AND|OR|NOT)\b', text)
        if len(tokens) > 1 and any(t in ('AND', 'OR', 'NOT') for t in tokens):
            out = []
            for tok in tokens:
                t_strip = tok.strip()
                if not t_strip:
                    continue
                if t_strip in ('AND', 'OR', 'NOT'):
                    out.append(t_strip)
                else:
                    out.append(f'{{{t_strip}}}')
            return ' '.join(out)

        # Full span exact phrase match
        return f'{{{text}}}'


# ---------------------------------------------------------------------------
# Criterion Compilers (Oracle Relational Candidates)
# ---------------------------------------------------------------------------

def _compile_labeling_type(value, bag, base_table=BASE_TABLE_HUMAN, warnings=None, alias='s'):
    """The whole labelingType criterion: DOCUMENT_TYPE values AND format group."""
    clauses = [c for c in (
        _compile_labeling_type_values(value, bag, alias=alias),
        _compile_labeling_format(value, base_table=base_table, warnings=warnings, alias=alias),
    ) if c]
    if not clauses:
        return None
    return '(' + ' AND '.join(clauses) + ')'


def _compile_labeling_type_values(value, bag, alias='s'):
    """The DOCUMENT_TYPE half of labelingType -- the `labelingTypes` facet."""
    values = _as_list(value.get('values'))
    if not values:
        return None

    exact_vals = []
    wildcard_clauses = []
    for v in values:
        v_clean = v.strip()
        if not v_clean:
            continue
        if '%' in v_clean:
            p_like = bag.add(f'%{v_clean.strip("%").upper()}%')
            wildcard_clauses.append(f"UPPER({alias}.DOCUMENT_TYPE) LIKE {p_like}")
        else:
            exact_vals.append(v_clean.upper())

    clauses = list(wildcard_clauses)
    if exact_vals:
        p_list = ', '.join([bag.add(ev) for ev in exact_vals])
        clauses.append(f"UPPER({alias}.DOCUMENT_TYPE) IN ({p_list})")

    return '(' + ' OR '.join(clauses) + ')' if clauses else None


def _compile_labeling_format(value, base_table=BASE_TABLE_HUMAN, warnings=None, alias='s'):
    """
    The PLR / non-PLR half of labelingType -- the `labelingFormat` facet.

    FORMAT_GROUP is a DGV_SUM_RX_SPL column; SUM_SPL does not classify PLR.
    """
    plr = str(value.get('plr') or value.get('formatGroup') or 'all').lower()
    if plr not in ('plr', '1', 'non_plr', 'non-plr', '2', 'unclassified', 'other', '3'):
        return None

    if base_table != BASE_TABLE_HUMAN:
        if warnings is not None:
            warnings.append(
                'PLR / non-PLR format is only classified for CDER-CBER labels; '
                'the format filter was ignored for the All FDA scope.'
            )
        return None
    if plr in ('plr', '1'):
        return f'{alias}.FORMAT_GROUP = 1'
    if plr in ('non_plr', 'non-plr', '2'):
        return f'{alias}.FORMAT_GROUP = 2'
    return f'({alias}.FORMAT_GROUP IS NULL OR {alias}.FORMAT_GROUP NOT IN (1, 2))'


def _compile_application_type(value, bag, alias='s', base_table=BASE_TABLE_HUMAN):
    """
    Compile an applicationType criterion into Oracle SQL using exact discrete IN matching
    against druglabel.SUM_SPL_MKT_CAT when no wildcards are present.
    """
    values = _as_list(value.get('values'))
    is_rld = bool(value.get('isRld') or value.get('is_rld'))

    if not values and not is_rld:
        return None

    clauses = []
    if values:
        exact_vals = []
        wildcard_clauses = []
        for v in values:
            v_clean = v.strip()
            if not v_clean:
                continue
            if '%' in v_clean:
                p_like = bag.add(f'%{v_clean.strip("%").upper()}%')
                wildcard_clauses.append(
                    f"{alias}.SPL_ID IN (SELECT mc.SPL_ID FROM druglabel.SUM_SPL_MKT_CAT mc WHERE UPPER(mc.CATEGORY_SPL_ACCEPTABLE_TERM) LIKE {p_like})"
                )
            else:
                exact_vals.append(v_clean.upper())

        app_clauses = list(wildcard_clauses)
        if exact_vals:
            p_list = ', '.join([bag.add(ev) for ev in exact_vals])
            app_clauses.append(
                f"{alias}.SPL_ID IN (SELECT mc.SPL_ID FROM druglabel.SUM_SPL_MKT_CAT mc WHERE UPPER(mc.CATEGORY_SPL_ACCEPTABLE_TERM) IN ({p_list}))"
            )
        if app_clauses:
            clauses.append('(' + ' OR '.join(app_clauses) + ')')

    if is_rld:
        clauses.append(
            f"{alias}.SPL_ID IN (SELECT rld.SPL_ID FROM druglabel.SUM_SPL_RLD rld WHERE UPPER(rld.RLD) = 'YES')"
        )

    return '(' + ' AND '.join(clauses) + ')' if clauses else None


def _compile_route(value, bag, alias='s'):
    values = _as_list(value.get('values'))
    if not values:
        return None
    exact_vals = []
    wildcard_clauses = []
    col = f'{alias}.ROUTES' if alias == 'm' else f'{alias}.ROUTES_OF_ADMINISTRATION'

    for v in values:
        v_clean = v.strip()
        if not v_clean:
            continue
        if '%' in v_clean:
            p = bag.add(f'%{v_clean.strip("%").upper()}%')
            wildcard_clauses.append(f'UPPER({col}) LIKE {p}')
        else:
            exact_vals.append(v_clean.upper())

    clauses = list(wildcard_clauses)
    if exact_vals:
        p_list = ', '.join([bag.add(ev) for ev in exact_vals])
        clauses.append(
            f'{alias}.SPL_ID IN (SELECT r.SPL_ID FROM druglabel.SUM_SPL_ROUTE r WHERE UPPER(r.ROUTE_SPL_ACCEPTABLE_TERM) IN ({p_list}))'
        )
    return '(' + ' OR '.join(clauses) + ')' if clauses else None


def _compile_dosage_form(value, bag, alias='s'):
    values = _as_list(value.get('values'))
    if not values:
        return None
    exact_vals = []
    wildcard_clauses = []
    col = f'{alias}.DOSAGE_FORMS'

    for v in values:
        v_clean = v.strip()
        if not v_clean:
            continue
        if '%' in v_clean:
            p = bag.add(f'%{v_clean.strip("%").upper()}%')
            wildcard_clauses.append(f'UPPER({col}) LIKE {p}')
        else:
            exact_vals.append(v_clean.upper())

    clauses = list(wildcard_clauses)
    if exact_vals:
        p_list = ', '.join([bag.add(ev) for ev in exact_vals])
        clauses.append(
            f'{alias}.SPL_ID IN (SELECT d.SPL_ID FROM druglabel.SUM_SPL_DOSAGEFORM d WHERE UPPER(d.PRODUCT_DOSAGE_FORM_TERM) IN ({p_list}))'
        )
    return '(' + ' OR '.join(clauses) + ')' if clauses else None


def _compile_dea_schedule(value, bag):
    """
    DEA controlled-substance schedule, via PROD_DEA joined to DEA_SCHEDULE.
    """
    values = _as_list(value.get('values'))
    clean_vals = [v.strip().upper() for v in values if v.strip()]
    if not clean_vals:
        return None
    p_list = ', '.join([bag.add(cv) for cv in clean_vals])
    return (
        f"s.SPL_ID IN (SELECT dea.SPL_ID FROM druglabel.PROD_DEA dea "
        f"WHERE UPPER(dea.NCIT_DEA_NAME) IN ({p_list}) OR UPPER(dea.NCIT_DEA_CODE) IN ({p_list}))"
    )


def _compile_active_moiety(value, bag):
    """
    Active moiety, which is not the same thing as active ingredient: the moiety
    is the therapeutically active part of the molecule, so a search for
    "amphetamine" catches its salts where an ingredient search would not.

    SUM_SPL_ACT_MOIETY_NAME and _UNII are the only two tables in DRUGLABEL
    indexed name-first (IX_SUMSPLACTMOIETYNAME_SPLID is on
    (ACTIVE_MOIETY_NAME, SPL_ID)), so an equality or prefix predicate on the
    name is an index range scan rather than a table scan. A bare 'contains'
    would throw that away, so it is only used when the caller asks for it.
    """
    terms = _as_list(value.get('terms')) or _split_terms(value.get('text'))
    if not terms:
        return None
    op = value.get('op') or 'equals'

    clauses = []
    for term in terms:
        t = term.strip().upper()
        if not t:
            continue
        if _UNII_RE.match(t):
            p = bag.add(t)
            clauses.append(
                'EXISTS (SELECT 1 FROM druglabel.SUM_SPL_ACT_MOIETY_UNII mu '
                f'WHERE mu.SPL_ID = s.SPL_ID AND UPPER(mu.ACTIVE_MOIETY_UNII) = {p})'
            )
            continue
        if op == 'contains':
            p = bag.add(f'%{t}%')
            pred = f'UPPER(mn.ACTIVE_MOIETY_NAME) LIKE {p}'
        elif op == 'startsWith':
            p = bag.add(f'{t}%')
            pred = f'UPPER(mn.ACTIVE_MOIETY_NAME) LIKE {p}'
        else:
            p = bag.add(t)
            pred = f'UPPER(mn.ACTIVE_MOIETY_NAME) = {p}'
        clauses.append(
            'EXISTS (SELECT 1 FROM druglabel.SUM_SPL_ACT_MOIETY_NAME mn '
            f'WHERE mn.SPL_ID = s.SPL_ID AND {pred})'
        )
    return '(' + ' OR '.join(clauses) + ')' if clauses else None


def _compile_product_name(value, bag, base_table=BASE_TABLE_HUMAN):
    field = value.get('field') or 'any'
    op = value.get('op') or 'contains'
    if value.get('entityNamesResolved'):
        names = list(dict.fromkeys(str(t).strip() for t in _as_list(value.get('candidateNames')) if str(t).strip()))
        if not names:
            return '1 = 0'
        exact_clauses = []
        for name in names:
            p = bag.add(name.upper())
            if field == 'trade':
                match = f'UPPER(p.NAME) = {p}'
            elif field == 'generic':
                match = f'UPPER(p.NORMD_GENERIC_NAME) = {p}'
            else:
                match = f'(UPPER(p.NAME) = {p} OR UPPER(p.NORMD_GENERIC_NAME) = {p})'
            exact_clauses.append(
                'EXISTS (SELECT 1 FROM druglabel.SPL_PROD p '
                f'WHERE p.SPL_ID = s.SPL_ID AND {match})'
            )
        return '(' + ' OR '.join(exact_clauses) + ')'
    terms = _split_terms(value.get('text'))
    if not terms:
        return None

    # The moiety rollup column only exists on SUM_SPL. On DGV_SUM_RX_SPL the
    # equivalent reach is the SUM_SPL_ACT_MOIETY_NAME detail table, joined on
    # SPL_ID -- same coverage, and it keeps the name-first index in play.
    has_moiety_column = base_table == BASE_TABLE_ALL

    clauses = []
    for term in terms:
        term_up = term.upper()
        if op == 'equals':
            pat = term_up
        elif op == 'startsWith':
            pat = f'{term_up}%'
        else:
            pat = f'%{term_up}%'
        def match(column):
            if op == 'equals':
                return f'UPPER({column}) = {bag.add(pat)}'
            return name_match_sql(column, pat, bag.add, oracle=True)

        if field in ('trade', 'generic'):
            moiety_pred = None
        elif has_moiety_column:
            moiety_pred = match('s.ACT_MOIETY_NAMES')
        else:
            moiety_pred = (
                'EXISTS (SELECT 1 FROM druglabel.SUM_SPL_ACT_MOIETY_NAME mn '
                f"WHERE mn.SPL_ID = s.SPL_ID AND {match('mn.ACTIVE_MOIETY_NAME')})"
            )

        if field == 'trade':
            sub = match('p.NAME')
        elif field == 'generic':
            sub = match('p.NORMD_GENERIC_NAME')
        elif field == 'unii':
            sub = f"({match('s.ACT_INGR_NAMES')} OR {moiety_pred})"
        else:
            sub = f"({match('p.NAME')} OR {match('p.NORMD_GENERIC_NAME')} OR {match('s.ACT_INGR_NAMES')} OR {moiety_pred})"

        if op == 'notContains':
            clauses.append(
                'NOT EXISTS (SELECT 1 FROM druglabel.SPL_PROD p WHERE p.SPL_ID = s.SPL_ID AND ' + sub + ')'
            )
        else:
            clauses.append(
                'EXISTS (SELECT 1 FROM druglabel.SPL_PROD p WHERE p.SPL_ID = s.SPL_ID AND ' + sub + ')'
            )
    return '(' + ' AND '.join(clauses) + ')'


def _compile_market_status(value, bag, alias='s'):
    status = (value.get('status') or '').strip().lower()
    min_date = (value.get('startDateMin') or '').replace('-', '').strip()
    max_date = (value.get('startDateMax') or '').replace('-', '').strip()
    values = {v.lower() for v in _as_list(value.get('values'))}

    conds = []

    # Status filter
    if status == 'active' or 'marketed' in values:
        conds.append(
            "(mkt.HIGH_DATE IS NULL OR mkt.HIGH_DATE >= TO_CHAR(SYSDATE, 'YYYYMMDD') OR UPPER(mkt.MARKET_STATUS) LIKE '%ACTIVE%')"
        )
    elif status in ('completed', 'discontinued') or 'discontinued' in values:
        conds.append(
            "((mkt.HIGH_DATE IS NOT NULL AND mkt.HIGH_DATE < TO_CHAR(SYSDATE, 'YYYYMMDD')) OR UPPER(mkt.MARKET_STATUS) LIKE '%COMPLETED%' OR UPPER(mkt.MARKET_STATUS) LIKE '%DISCONTINUED%')"
        )
    elif status:
        p_st = bag.add(f'%{status.upper()}%')
        conds.append(f"UPPER(mkt.MARKET_STATUS) LIKE {p_st}")

    # Start Date Min / Max (against LOW_DATE in PROD_MKT_ACT)
    if min_date:
        p_min = bag.add(min_date)
        conds.append(f"mkt.LOW_DATE >= {p_min}")
    if max_date:
        p_max = bag.add(max_date)
        conds.append(f"mkt.LOW_DATE <= {p_max}")

    res = []
    if conds:
        res.append(
            f"{alias}.SPL_ID IN (SELECT mkt.SPL_ID FROM druglabel.PROD_MKT_ACT mkt WHERE {' AND '.join(conds)})"
        )

    if not res:
        return None

    return '(' + ' AND '.join(res) + ')'


def _compile_repacker(value, bag, alias='s'):
    mode = (value.get('mode') or '').strip().lower()
    if mode in ('exclude', 'remove', 'no_repack', 'remove_repacker'):
        return (
            f"NOT EXISTS (SELECT 1 FROM druglabel.DGV_SPL_PROD rp "
            f"WHERE rp.SPL_ID = {alias}.SPL_ID AND TRIM(rp.EQUIV_TO_NDC_CODE) IS NOT NULL)"
        )
    return None


def _compile_single_ingredient(value, alias='s'):
    if value.get('singleIngredient'):
        return (
            f"(SELECT COUNT(DISTINCT UPPER(TRIM(ai.UNII))) "
            f"FROM druglabel.SUM_SPL_ACT_INGR_UNII ai "
            f"WHERE ai.SPL_ID = {alias}.SPL_ID AND TRIM(ai.UNII) IS NOT NULL) = 1"
        )
    return None


def _compile_single_dosage_form(value, alias='s'):
    if value.get('singleDosageForm'):
        return (
            f"(SELECT COUNT(DISTINCT UPPER(TRIM(d.PRODUCT_DOSAGE_FORM_TERM))) "
            f"FROM druglabel.SUM_SPL_DOSAGEFORM d "
            f"WHERE d.SPL_ID = {alias}.SPL_ID AND TRIM(d.PRODUCT_DOSAGE_FORM_TERM) IS NOT NULL) = 1"
        )
    return None


def _compile_single_route(value, alias='s'):
    if value.get('singleRoute'):
        return (
            f"(SELECT COUNT(DISTINCT UPPER(TRIM(r.ROUTE_SPL_ACCEPTABLE_TERM))) "
            f"FROM druglabel.SUM_SPL_ROUTE r "
            f"WHERE r.SPL_ID = {alias}.SPL_ID AND TRIM(r.ROUTE_SPL_ACCEPTABLE_TERM) IS NOT NULL) = 1"
        )
    return None


def _oracle_norm_num_sql(col, default_val):
    """Normalizes an Oracle NUMBER or VARCHAR2 numeric string (e.g. '10.0' -> '10', '.5' -> '0.5')."""
    s = f"TRIM(TO_CHAR({col}))"
    stripped = (
        f"CASE WHEN INSTR({s}, '.') > 0 "
        f"THEN RTRIM(RTRIM({s}, '0'), '.') "
        f"ELSE {s} END"
    )
    return (
        f"NVL(CASE WHEN SUBSTR({stripped}, 1, 1) = '.' "
        f"THEN '0' || {stripped} "
        f"ELSE {stripped} END, '{default_val}')"
    )


def _compile_single_strength(value, alias='s'):
    if value.get('singleStrength'):
        # Compatible with IS_ACTIVE stored as NUMBER (1/0) or VARCHAR2 ('Y'/'N', '1'/'0')
        active_pi0 = "UPPER(TRIM(TO_CHAR(pi0.IS_ACTIVE))) IN ('1', 'Y')"
        active_pi1 = "UPPER(TRIM(TO_CHAR(pi1.IS_ACTIVE))) IN ('1', 'Y')"
        active_pi2 = "UPPER(TRIM(TO_CHAR(pi2.IS_ACTIVE))) IN ('1', 'Y')"
        active_pi3 = "UPPER(TRIM(TO_CHAR(pi3.IS_ACTIVE))) IN ('1', 'Y')"
        n1 = _oracle_norm_num_sql('pi1.QTY_NUMER_VAL', '0')
        n3 = _oracle_norm_num_sql('pi3.QTY_NUMER_VAL', '0')
        d1 = _oracle_norm_num_sql('pi1.QTY_DENOM_VAL', '1')
        d3 = _oracle_norm_num_sql('pi3.QTY_DENOM_VAL', '1')
        return (
            f"(NOT EXISTS (SELECT 1 FROM druglabel.SUM_SPL_DOSAGEFORM dk "
            f"WHERE dk.SPL_ID = {alias}.SPL_ID AND UPPER(TRIM(dk.PRODUCT_DOSAGE_FORM_TERM)) = 'KIT') "
            f"AND EXISTS (SELECT 1 FROM druglabel.PROD_INGR pi0 "
            f"WHERE pi0.SPL_ID = {alias}.SPL_ID AND {active_pi0} AND pi0.QTY_NUMER_VAL IS NOT NULL) "
            f"AND NOT EXISTS ("
            f"SELECT 1 FROM druglabel.PROD_INGR pi1 "
            f"JOIN druglabel.PROD_INGR pi2 ON pi2.SPL_ID = pi1.SPL_ID "
            f"AND pi2.PRODUCT_ID <> pi1.PRODUCT_ID AND {active_pi2} AND pi2.QTY_NUMER_VAL IS NOT NULL "
            f"WHERE pi1.SPL_ID = {alias}.SPL_ID AND {active_pi1} AND pi1.QTY_NUMER_VAL IS NOT NULL "
            f"AND NOT EXISTS ("
            f"SELECT 1 FROM druglabel.PROD_INGR pi3 "
            f"WHERE pi3.SPL_ID = pi1.SPL_ID AND pi3.PRODUCT_ID = pi2.PRODUCT_ID AND {active_pi3} "
            f"AND NVL(UPPER(TRIM(pi3.UNII)), '-') = NVL(UPPER(TRIM(pi1.UNII)), '-') "
            f"AND {n3} = {n1} "
            f"AND NVL(UPPER(TRIM(pi3.QTY_NUMER_UNIT)), '-') = NVL(UPPER(TRIM(pi1.QTY_NUMER_UNIT)), '-') "
            f"AND {d3} = {d1} "
            f"AND NVL(UPPER(TRIM(pi3.QTY_DENOM_UNIT)), '-') = NVL(UPPER(TRIM(pi1.QTY_DENOM_UNIT)), '-')"
            f")))"
        )
    return None


def _compile_customized_filter(value, bag, alias='s'):
    clauses = [
        c for c in (
            _compile_single_ingredient(value, alias=alias),
            _compile_single_dosage_form(value, alias=alias),
            _compile_single_route(value, alias=alias),
            _compile_single_strength(value, alias=alias),
        )
        if c
    ]
    if not clauses:
        return None
    return '(' + ' AND '.join(clauses) + ')'


def _meddra_selection(value):
    """
    The PTs, the LLTs and the LLTs to leave out, from either shape of the
    criterion.

    The panel used to hold one list at one level; it now holds a PT row and an
    LLT row at once, because a PT is only a handle for its LLTs and the user
    needs to be able to drop the ones that do not belong. Queries written
    against the old shape -- saved URLs, and everything /translate emits --
    still arrive as {level, terms}, so those terms are folded into whichever
    row `level` names. A level with no row of its own (HLT / HLGT / SOC) keeps
    them as they are and is compiled by the same generic path as before.
    """
    level = (value.get('level') or 'llt').lower()
    legacy = _as_list(value.get('terms')) or _split_terms(value.get('text'))
    pts = list(_as_list(value.get('ptTerms')))
    llts = list(_as_list(value.get('lltTerms')))
    excluded = [str(x).strip() for x in _as_list(value.get('excludedLlts')) if str(x).strip()]

    other = []
    if legacy:
        if level == 'pt':
            pts.extend(legacy)
        elif level == 'llt':
            llts.extend(legacy)
        else:
            other = list(legacy)
    return level, pts, llts, excluded, other


def _oracle_chunked_in(column_sql, items, bag, chunk_size=999):
    """
    Renders an IN predicate safely chunked to <= 999 elements to avoid
    Oracle ORA-01795: maximum number of expressions in a list is 1000.
    """
    if not items:
        return '1 = 0'
    params = [bag.add(x) for x in items]
    if len(params) <= chunk_size:
        return f"{column_sql} IN ({', '.join(params)})"
    chunks = [params[i:i + chunk_size] for i in range(0, len(params), chunk_size)]
    return f"({' OR '.join(f'{column_sql} IN ({chr(44).join(c)})' for c in chunks)})"


def _meddra_exclusion_clause(excluded, bag):
    """
    `AND UPPER(llt.LLT_NAME) NOT IN (...)`, for the widening branches only.

    Every branch that widens a term into its LLTs selects from
    meddra.low_level_term under the alias `llt`, so the filter attaches to the
    same row the branch is about to return. It excludes by name rather than by
    code because the name is what the panel showed and what the user unticked;
    resolving it back to a code here would only add a join the outer IN already
    performs.
    """
    if not excluded:
        return ''
    params = [bag.add(x.upper()) for x in excluded]
    return f" AND UPPER(llt.LLT_NAME) NOT IN ({', '.join(params)})"


def _meddra_llt_codes_sql(level, term, bag, exclude_sql=''):
    """
    The LLT codes one term stands for, as a subquery.

    Label prose writes the LLT, never the grouping above it, so every level
    resolves downward to LLT codes and the caller matches those against
    SPL_SEC_MEDDRA_LLT_OCC. A bare number is read as a MedDRA code at that
    level; anything else is matched as text.

    `exclude_sql` is appended only where it can bind -- the branches that widen
    a term into LLTs beneath it. An LLT picked outright is already the leaf, so
    there is nothing under it to exclude.
    """
    t_clean = str(term).strip()
    if not t_clean:
        return None

    if t_clean.isdigit():
        # Numeric MedDRA Code
        p_code = bag.add(int(t_clean))
        if level == 'llt':
            return f"SELECT {p_code} FROM DUAL"
        if level == 'pt':
            return (
                f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
                f"WHERE llt.PT_CODE = {p_code}{exclude_sql}"
            )
        # Levels above PT (HLT, HLGT, SOC) are disabled to prevent performance timeouts
        return None

    # Text MedDRA term
    if '%' in t_clean:
        pattern = f"%{t_clean.strip('%').upper()}%"
        match_op = 'LIKE'
    else:
        pattern = t_clean.upper()
        match_op = '='

    if level == 'llt':
        return (
            f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
            f"WHERE {name_match_sql('llt.LLT_NAME', pattern, bag.add, oracle=True, equals=(match_op == '='))}"
        )
    if level == 'pt':
        return (
            f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
            f"JOIN meddra.preferred_term pt ON pt.PT_CODE = llt.PT_CODE "
            f"WHERE {name_match_sql('pt.PT_NAME', pattern, bag.add, oracle=True, equals=(match_op == '='))}{exclude_sql}"
        )
    # Levels above PT (HLT, HLGT, SOC) are disabled
    return None


def _compile_meddra(value, bag, expand_meddra=None, alias='s', warnings=None):
    level, pts, llts, excluded, other = _meddra_selection(value)
    if level in ('soc', 'hlgt', 'hlt') or (other and level not in ('pt', 'llt')):
        if warnings is not None:
            warnings.append(
                f"MedDRA search above Preferred Term (PT) level (requested level '{level.upper()}') is disabled to prevent query timeouts. Please specify a Preferred Term (PT) or Lowest Level Term (LLT)."
            )
        other = []
    if not (pts or llts or other or value.get('resolvedLltCodesReady')):
        return None

    sections = _as_list(value.get('sections'))

    # Section filter inside SPL_SEC_MEDDRA_LLT_OCC.
    # SEC_TYPE_CODE is a LOINC code (e.g. "34084-4"), never a label like
    # "ADVERSE REACTIONS". Resolve any human-readable section names or
    # LOINC-prefixed display labels to their bare LOINC code(s) first,
    # mirroring the same logic used for the full-text/labelingSection path.
    sec_clause = ""
    if sections:
        loinc_set = set()
        for s in sections:
            # Skip virtual/non-LOINC sections that have no OCC rows.
            if s in ('SPLTITLE', 'Product Title', '43683-2',
                     'Initial U.S. Approval [4 Digit Year]'):
                continue
            # Already a bare LOINC code (digits and hyphens only).
            if re.match(r'^[\d.\-]+$', s):
                loinc_set.add(s)
            else:
                # Strip a leading "N " or "N.N " section-number prefix
                # (e.g. "6 ADVERSE REACTIONS" -> "ADVERSE REACTIONS").
                clean = re.sub(r'^[0-9]+(\.[0-9]+)*\s*', '', s).strip().upper()
                if clean in TITLE_TO_LOINCS:
                    for loinc in TITLE_TO_LOINCS[clean]:
                        loinc_set.add(loinc)
                else:
                    # Partial match — "WARNINGS" inside "WARNINGS AND PRECAUTIONS"
                    for key, loincs in TITLE_TO_LOINCS.items():
                        if clean and (clean in key or key in clean):
                            for loinc in loincs:
                                loinc_set.add(loinc)
        if loinc_set:
            sec_params = [bag.add(loinc) for loinc in loinc_set]
            sec_clause = f" AND occ.SEC_TYPE_CODE IN ({', '.join(sec_params)})"

    # MedDRA terminology is resolved against the application's local MedDRA
    # dictionary. When present, these codes are authoritative for this query;
    # do not re-resolve term names against Oracle's potentially different
    # MedDRA release.
    if value.get('resolvedLltCodesReady'):
        codes = list(dict.fromkeys(int(code) for code in _as_list(value.get('resolvedLltCodes')) if str(code).isdigit()))
        if not codes:
            if warnings is not None:
                warnings.append(
                    'No selected MedDRA term could be resolved in the local MedDRA dictionary; the MedDRA criterion matched no labels.'
                )
            return '1 = 0'
        in_clause = _oracle_chunked_in("occ.LLT_CODE", codes, bag)
        return (
            f"{alias}.SET_ID IN (SELECT occ.SET_ID FROM druglabel.SPL_SEC_MEDDRA_LLT_OCC occ "
            f"WHERE 1=1{sec_clause} AND {in_clause})"
        )

    exclude_sql = _meddra_exclusion_clause(excluded, bag)

    # A PT widens, so it carries the exclusions; an LLT is already the leaf and
    # cannot. The branches are OR'd, which is also what decides how the two
    # rows interact: an LLT dropped from a PT but also picked outright on the
    # LLT row is still searched, because that pick is its own branch.
    plans = (
        [(pt, 'pt', exclude_sql) for pt in pts]
        + [(llt, 'llt', '') for llt in llts]
        + [(term, level, exclude_sql) for term in other]
    )

    # High-performance batching: group exact terms and codes into set-based queries
    # instead of creating N separate subqueries joined with costly UNIONS.
    pt_codes_numeric = []
    pt_exact_names = []
    pt_wildcards = []

    llt_codes_numeric = []
    llt_exact_names = []
    llt_wildcards = []

    for term, term_level, term_exclude in plans:
        t_clean = str(term).strip()
        if not t_clean:
            continue
        if term_level == 'pt':
            if t_clean.isdigit():
                pt_codes_numeric.append(int(t_clean))
            elif '%' in t_clean:
                pt_wildcards.append((t_clean, term_exclude))
            else:
                pt_exact_names.append(t_clean)
        elif term_level == 'llt':
            if t_clean.isdigit():
                llt_codes_numeric.append(int(t_clean))
            elif '%' in t_clean:
                llt_wildcards.append(t_clean)
            else:
                llt_exact_names.append(t_clean)

    llt_subqueries = []

    # 1. Batched exact PT names (all 100+ terms evaluated in a single indexed join)
    if pt_exact_names:
        pt_variants = []
        for name in pt_exact_names:
            vars_ = separator_variants(name)
            if vars_:
                pt_variants.extend(v.upper() for v in vars_)
            else:
                pt_variants.append(name.upper())
        pt_variants = list(dict.fromkeys(pt_variants))
        pt_in = _oracle_chunked_in("UPPER(pt.PT_NAME)", pt_variants, bag)
        llt_subqueries.append(
            f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
            f"JOIN meddra.preferred_term pt ON pt.PT_CODE = llt.PT_CODE "
            f"WHERE {pt_in}{exclude_sql}"
        )

    # 2. Batched numeric PT codes
    if pt_codes_numeric:
        pt_codes_numeric = list(dict.fromkeys(pt_codes_numeric))
        pt_code_in = _oracle_chunked_in("llt.PT_CODE", pt_codes_numeric, bag)
        llt_subqueries.append(
            f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
            f"WHERE {pt_code_in}{exclude_sql}"
        )

    # 3. Batched exact LLT names
    if llt_exact_names:
        llt_variants = []
        for name in llt_exact_names:
            vars_ = separator_variants(name)
            if vars_:
                llt_variants.extend(v.upper() for v in vars_)
            else:
                llt_variants.append(name.upper())
        llt_variants = list(dict.fromkeys(llt_variants))
        llt_in = _oracle_chunked_in("UPPER(llt.LLT_NAME)", llt_variants, bag)
        llt_subqueries.append(
            f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
            f"WHERE {llt_in}"
        )

    # 4. Batched numeric LLT codes
    if llt_codes_numeric:
        llt_codes_numeric = list(dict.fromkeys(llt_codes_numeric))
        llt_code_in = _oracle_chunked_in("llt.LLT_CODE", llt_codes_numeric, bag)
        llt_subqueries.append(
            f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
            f"WHERE {llt_code_in}"
        )

    # 5. Wildcard PT terms
    for pattern_raw, term_exclude in pt_wildcards:
        pat = f"%{pattern_raw.strip('%').upper()}%"
        p_bind = bag.add(pat)
        llt_subqueries.append(
            f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
            f"JOIN meddra.preferred_term pt ON pt.PT_CODE = llt.PT_CODE "
            f"WHERE UPPER(pt.PT_NAME) LIKE {p_bind}{term_exclude}"
        )

    # 6. Wildcard LLT terms
    for pattern_raw in llt_wildcards:
        pat = f"%{pattern_raw.strip('%').upper()}%"
        p_bind = bag.add(pat)
        llt_subqueries.append(
            f"SELECT llt.LLT_CODE FROM meddra.low_level_term llt "
            f"WHERE UPPER(llt.LLT_NAME) LIKE {p_bind}"
        )

    if not llt_subqueries:
        return None

    if len(llt_subqueries) == 1:
        combined_llt_sql = llt_subqueries[0]
    else:
        combined_llt_sql = '\nUNION\n'.join(llt_subqueries)

    return (
        f"{alias}.SET_ID IN (SELECT occ.SET_ID FROM druglabel.SPL_SEC_MEDDRA_LLT_OCC occ "
        f"WHERE 1=1{sec_clause} AND occ.LLT_CODE IN ({combined_llt_sql}))"
    )


def _compile_pharm_class(value, bag, alias='s'):
    """
    Pharmacologic class.

    EPC is denormalized onto the summary row, so it stays a direct match on
    s.EPC. The other three class types are not: MoA, PE and CS live in NDF-RT,
    reached by SPL -> active ingredient UNII -> NDF-RT concept:

        SUM_SPL_ACT_INGR_UNII (SPL_ID, UNII)     PK, indexed
          -> INGR_NDFRT_CONCEPT (INGR_UNII, NDFRT_NUI)  PK, indexed
          -> NDFRT_CONCEPT (NUI, NAME, CAT)             PK on NUI

    NDFRT_CONCEPT.CAT holds the class type. Its exact vocabulary is not in the
    schema dump, so CAT is matched with LIKE against the tokens the Postgres
    side uses in substance_indexing.indexing_type ('EPC', 'MoA', 'PE',
    'Chemical'), which is the same source vocabulary. Verify against
    `SELECT DISTINCT CAT FROM DRUGLABEL.NDFRT_CONCEPT` before relying on the
    class-type filter; an unmatched CAT narrows results rather than widening
    them, so a mismatch fails closed.
    """
    terms = _as_list(value.get('terms')) or _split_terms(value.get('text'))
    if not terms:
        return None

    class_type = (value.get('classType') or 'any').lower()

    clauses = []
    if class_type in ('any', 'epc'):
        placeholders = [bag.add(t.strip().upper()) for t in terms if t.strip()]
        if placeholders:
            clauses.append(f"{alias}.SPL_ID IN (SELECT e.SPL_ID FROM druglabel.SUM_SPL_EPC e WHERE UPPER(e.EPC) IN ({', '.join(placeholders)}))")
    if class_type in ('any', 'moa', 'pe', 'cs'):
        cat_token = {'moa': 'MOA', 'pe': 'PE', 'cs': 'CHEMICAL'}.get(class_type)
        cat_clause = f' AND UPPER(nc.CAT) LIKE {bag.add(f"%{cat_token}%")}' if cat_token else ''
        for t in terms:
            p = bag.add(t.upper())
            clauses.append(
                'EXISTS (SELECT 1 FROM druglabel.SUM_SPL_ACT_INGR_UNII ai '
                'JOIN druglabel.INGR_NDFRT_CONCEPT inc ON inc.INGR_UNII = ai.UNII '
                'JOIN druglabel.NDFRT_CONCEPT nc ON nc.NUI = inc.NDFRT_NUI '
                f'WHERE ai.SPL_ID = {alias}.SPL_ID AND UPPER(nc.NAME) = {p}{cat_clause})'
            )
    return '(' + ' OR '.join(clauses) + ')' if clauses else None


def _compile_identifier(value, bag):
    alts = []
    set_spl_guid = str(value.get('setSplGuid') or '').strip()
    set_spl_guids = _as_list(value.get('setSplGuids'))
    appl_kind = str(value.get('applKind') or '').strip().upper()
    appl_num = str(value.get('applNum') or '').strip()
    unii_code = str(value.get('uniiCode') or '').strip().upper()
    unii_target = str(value.get('uniiTarget') or 'active').lower()
    ndc_code = str(value.get('ndcCode') or '').strip()

    # Collect all SET IDs / SPL GUIDs without wildcards (pure exact matching)
    all_guids = []
    if set_spl_guid:
        all_guids.append(set_spl_guid.lower())
    for g in set_spl_guids:
        g_clean = str(g).strip().lower()
        if g_clean and g_clean not in all_guids:
            all_guids.append(g_clean)

    if all_guids:
        if len(all_guids) == 1:
            p = bag.add(all_guids[0])
            alts.append(f'(s.SET_ID = {p} OR s.SPL_GUID = {p})')
        else:
            p_list = ', '.join([bag.add(g) for g in all_guids])
            alts.append(f'(s.SET_ID IN ({p_list}) OR s.SPL_GUID IN ({p_list}))')

    if appl_num:
        digits = re.sub(r'\D', '', appl_num)
        if digits:
            stripped = digits.lstrip('0') or '0'
            if appl_kind:
                kind_re = re.escape(appl_kind)
                p = bag.add(f'(^|[;,[:space:]]){kind_re}[[:space:]]*0*{stripped}([^0-9]|$)')
            else:
                p = bag.add(f'(^|[^0-9])0*{stripped}([^0-9]|$)')
            alts.append(f'REGEXP_LIKE(UPPER(s.APPR_NUM), {p})')
    elif appl_kind:
        kind_re = re.escape(appl_kind)
        p = bag.add(f'(^|[;,[:space:]]){kind_re}([[:space:]]|[0-9]|$)')
        alts.append(f'REGEXP_LIKE(UPPER(s.APPR_NUM), {p})')

    if unii_code:
        p_unii = bag.add(unii_code)
        if unii_target == 'moiety':
            alts.append(
                f's.SPL_ID IN (SELECT mu.SPL_ID FROM druglabel.SUM_SPL_ACT_MOIETY_UNII mu '
                f'WHERE UPPER(mu.ACTIVE_MOIETY_UNII) = {p_unii})'
            )
        else:
            alts.append(
                f's.SPL_ID IN (SELECT ing.SPL_ID FROM druglabel.SUM_SPL_GEN_PROD_ACT_INGR_UNII ing '
                f'WHERE UPPER(ing.UNII) = {p_unii})'
            )

    if ndc_code:
        ndc_re = re.escape(ndc_code.upper())
        p_ndc = bag.add(f'(^|[;,[:space:]]){ndc_re}(-|[;,[:space:]]|$)')
        alts.append(f'(REGEXP_LIKE(UPPER(s.NDC_CODES), {p_ndc}) OR REGEXP_LIKE(UPPER(s.NDC3_CODES), {p_ndc}))')

    return '(' + ' AND '.join(alts) + ')' if alts else None


def compile_oracle_predicates(query, expand_meddra=None, capabilities=None,
                              base_table=BASE_TABLE_HUMAN):
    """
    Compiles the criteria tree down to its WHERE clause and full-text CTEs,
    stopping short of a statement.

    Split out of compile_oracle_query so the facet aggregates can be built over
    the identical predicate -- a facet count that disagrees with the result
    count is worse than no count at all, and the only way to guarantee they
    agree is to compile the predicate once.

    Returns: (text_cte_sql, where_sql, params_dict, warnings_list)
    """
    if base_table not in (BASE_TABLE_HUMAN, BASE_TABLE_ALL):
        raise OracleQueryCompileError(f'Unknown base table: {base_table!r}')
    bag = OracleParamBag()
    warnings = []

    # One boolean expression per group, OR-ed at the end.
    group_exprs = []
    # Each text criterion becomes its own CTE of matching SPL_IDs, referenced
    # from the group expression by an IN. See the assembly below for why.
    text_ctes = []
    # Oracle requires every CONTAINS in a statement to carry a distinct label;
    # reusing one raises ORA-29900. Two full-text criteria is enough to hit it.
    contains_label = 0

    for group in (query.get('groups') or []):
        group_relational = []
        group_text = []
        for criterion in (group.get('criteria') or []):
            ctype = criterion.get('type')
            cval = criterion.get('value') or {}

            if ctype in ('fullText', 'labelingSection'):
                raw_text = cval.get('text') or ''
                is_common, _ = is_common_fulltext_query(raw_text)
                if is_common:
                    warnings.append(
                        f"Warning: Full-text search for common/generic word(s) ('{raw_text.strip()}') was omitted to prevent query timeouts. Please specify a more specific clinical term, condition, or multi-word phrase."
                    )
                    continue

                # Text matching using Oracle Text CONTAINS over SPL_SEC
                mode = cval.get('mode') or 'simple'
                text_query = _format_contains_query(raw_text, mode)
                sections = _as_list(cval.get('sections'))
                
                sec_loincs_set = set()
                for section in sections:
                    if text_query and section in ('SPLTITLE', '43683-2'):
                        continue
                    if re.match(r'^[\d.\-]+$', section):
                        sec_loincs_set.add(section)
                    else:
                        clean = re.sub(r'^[0-9]+(\.[0-9]+)*\s*', '', section).strip().upper()
                        sec_loincs_set.update(TITLE_TO_LOINCS.get(clean, [section]))

                clauses = []
                if sec_loincs_set:
                    # IN matches any selected section (union), even without text.
                    loinc_params = ', '.join(bag.add(code) for code in sorted(sec_loincs_set))
                    clauses.append(f'sec.LOINC_CODE IN ({loinc_params})')
                if text_query:
                    p = bag.add(text_query)
                    contains_label += 1
                    clauses.append(f'CONTAINS(sec.CONTENT_XML, {p}, {contains_label}) > 0')
                if clauses:
                    group_text.append(' AND '.join(clauses))
            elif ctype == 'labelingType':
                c = _compile_labeling_type(cval, bag, base_table=base_table, warnings=warnings)
                if c: group_relational.append(c)
            elif ctype == 'applicationType':
                c = _compile_application_type(cval, bag, base_table=base_table)
                if c: group_relational.append(c)
            elif ctype == 'route':
                c = _compile_route(cval, bag)
                if c: group_relational.append(c)
            elif ctype == 'dosageForm':
                c = _compile_dosage_form(cval, bag)
                if c: group_relational.append(c)
            elif ctype == 'deaSchedule':
                c = _compile_dea_schedule(cval, bag)
                if c: group_relational.append(c)
            elif ctype == 'activeMoiety':
                c = _compile_active_moiety(cval, bag)
                if c: group_relational.append(c)
            elif ctype == 'productName':
                c = _compile_product_name(cval, bag, base_table=base_table)
                if c: group_relational.append(c)
            elif ctype == 'marketStatus':
                c = _compile_market_status(cval, bag)
                if c: group_relational.append(c)
            elif ctype == 'meddra':
                c = _compile_meddra(cval, bag, expand_meddra, warnings=warnings)
                if c: group_relational.append(c)
            elif ctype == 'pharmClass':
                c = _compile_pharm_class(cval, bag)
                if c: group_relational.append(c)
            elif ctype == 'identifier':
                c = _compile_identifier(cval, bag)
                if c: group_relational.append(c)
            elif ctype == 'repacker':
                c = _compile_repacker(cval, bag, alias='s')
                if c: group_relational.append(c)
            elif ctype == 'customizedFilter':
                c = _compile_customized_filter(cval, bag, alias='s')
                if c: group_relational.append(c)
            else:
                warnings.append(f'Unsupported criterion "{ctype}" was ignored.')

        # Each text criterion gets its own CTE and its own membership test, so
        # two of them in one group are satisfied independently -- a label whose
        # Boxed Warning says one thing and whose Adverse Reactions says another
        # matches. Sharing one `sec` row would have required both in the *same*
        # section, and would also have leaked the first criterion's LOINC filter
        # onto the second.
        group_preds = list(group_relational)
        for clause in group_text:
            name = f'text_{len(text_ctes)}'
            text_ctes.append((name, clause))
            group_preds.append(f's.SPL_ID IN (SELECT SPL_ID FROM {name})')

        if group_preds:
            group_exprs.append('(' + ' AND '.join(group_preds) + ')')

    # Groups are alternatives -- the panel draws "OR" between them. They used to
    # be AND-ed, and the relational and text halves were AND-ed independently of
    # each other, so `(R1 AND T1) OR (R2 AND T2)` came out as
    # `R1 AND R2 AND T1 AND T2`.
    where_sql = ' OR '.join(group_exprs) if group_exprs else '1=1'

    # Each text criterion is resolved once, on its own, into a set of SPL_IDs.
    #
    # MATERIALIZE matters here: it forces the CTX domain index on CONTENT_XML to
    # drive its own scan exactly once, independent of the candidate set. The
    # alternative -- a correlated EXISTS against SPL_SEC -- would be a full scan
    # per candidate row, because SPL_SEC carries no index on SPL_ID (only
    # PK_SPLSEC on ID). Membership is then a hash semi-join against the
    # materialized set.
    #
    # Only SPL_ID is selected. Deduplicating fifteen VARCHAR2(4000) columns, as
    # this once did, sorts ~60KB rows to remove duplicates a single NUMBER
    # identifies just as well.
    text_cte_sql = ''.join(
        f"""{name} AS (
            SELECT /*+ MATERIALIZE */ DISTINCT sec.SPL_ID
            FROM druglabel.SPL_SEC sec
            WHERE {clause}
        ),
        """
        for name, clause in text_ctes
    )

    return text_cte_sql, where_sql, bag, warnings


# Facet category -> the compiler for its criterion type, called with alias='m'
# so the predicate reads off the matched CTE (see facets.oracle_facet_sql_combined)
# instead of the base table.
_CATEGORY_COMPILERS = {
    'labelingTypes': lambda cval, bag, base_table: _compile_labeling_type_values(
        cval, bag, alias='m'),
    'labelingFormat': lambda cval, bag, base_table: _compile_labeling_format(
        cval, base_table=base_table, alias='m'),
    'applicationTypes': lambda cval, bag, base_table: _compile_application_type(cval, bag, alias='m', base_table=base_table),
    'marketStatus': lambda cval, bag, base_table: _compile_market_status(cval, bag, alias='m'),
    'routes': lambda cval, bag, base_table: _compile_route(cval, bag, alias='m'),
    'dosageForms': lambda cval, bag, base_table: _compile_dosage_form(cval, bag, alias='m'),
    'pharmClasses': lambda cval, bag, base_table: _compile_pharm_class(cval, bag, alias='m'),
    'repacker': lambda cval, bag, base_table: _compile_repacker(cval, bag, alias='m'),
    'singleIngredient': lambda cval, bag, base_table: _compile_single_ingredient(cval, alias='m'),
    'singleDosageForm': lambda cval, bag, base_table: _compile_single_dosage_form(cval, alias='m'),
    'singleRoute': lambda cval, bag, base_table: _compile_single_route(cval, alias='m'),
    'singleStrength': lambda cval, bag, base_table: _compile_single_strength(cval, alias='m'),
}


def compile_active_category_predicates(query, bag, base_table=BASE_TABLE_HUMAN):
    """
    One compiled predicate per facet category the query currently filters on,
    aliased against `m` -- the materialized backbone CTE in the combined facet
    query -- rather than `s`, the base table in a normal search.

    This is what lets the facet endpoint run the (potentially expensive) search
    criteria exactly once: the backbone CTE carries only the real search
    criteria, and these predicates are layered back on in cheap per-row EXISTS
    / LIKE checks against the already-materialized candidate set, instead of
    recompiling and rerunning the whole query per active category.

    Multiple criteria of the same type (across groups) are OR-ed together,
    same as active_categories/strip_category treat them.
    """
    out = {}
    for category, (ctype, _fields) in CATEGORY_CRITERION.items():
        compile_fn = _CATEGORY_COMPILERS.get(category)
        if not compile_fn:
            continue
        preds = []
        for group in (query.get('groups') or []):
            for criterion in (group.get('criteria') or []):
                if criterion.get('type') != ctype:
                    continue
                cval = criterion.get('value') or {}
                p = compile_fn(cval, bag, base_table)
                if p:
                    preds.append(p)
        if preds:
            out[category] = preds[0] if len(preds) == 1 else '(' + ' OR '.join(preds) + ')'
    return out


def compile_oracle_query(query, sort=None, direction='desc', limit=50, offset=0, expand_meddra=None,
                         capabilities=None, base_table=BASE_TABLE_HUMAN):
    """
    Compiles an FDALabel criteria tree into an Oracle SQL query with candidate isolation.

    ``base_table`` selects the summary rollup the query is based on -- see
    BASE_TABLE_HUMAN and BASE_TABLE_ALL. It is not a pure substitution: the
    moiety and FORMAT_GROUP columns exist on only one rollup each, so it is
    threaded into the criterion compilers that read them.

    Returns: (sql_statement, parameters_dict, warnings_list)
    """
    text_cte_sql, where_sql, bag, warnings = compile_oracle_predicates(
        query, expand_meddra=expand_meddra, capabilities=capabilities, base_table=base_table,
    )

    if limit is not None:
        p_offset = bag.add(offset)
        p_limit = bag.add(limit)
        fetch_clause = f"OFFSET {p_offset} ROWS FETCH NEXT {p_limit} ROWS ONLY"
    else:
        fetch_clause = ""

    # Sort mapping
    oracle_sort_map = {
        'product': 'PRODUCT_NAMES',
        'generic': 'PRODUCT_NORMD_GENERIC_NAMES',
        'manufacturer': 'AUTHOR_ORG_NORMD_NAME',
        'appr_num': 'APPR_NUM',
        'market_category': 'MARKET_CATEGORIES',
        'doc_type': 'DOCUMENT_TYPE',
        'dosage_form': 'DOSAGE_FORMS',
        'route': 'ROUTES_OF_ADMINISTRATION',
        'revised_date': 'EFF_TIME',
        'approval_year': 'EFF_TIME',
        'set_id': 'SET_ID',
        'spl_id': 'SPL_GUID',
        'epc': 'EPC',
        'unii': 'ACT_INGR_UNIIS',
    }
    sort_column_name = oracle_sort_map.get(str(sort).lower(), 'EFF_TIME')
    sort_dir = 'ASC' if str(direction).lower() == 'asc' else 'DESC'
    order_clause = f"ORDER BY s.{sort_column_name} {sort_dir} NULLS LAST"

    # SPL_ID is carried through because it is the only key the detail tables
    # share with the summary rollup; SPL_GUID exists on DGV_SUM_RX_SPL and four
    # sibling rollups, and on nothing else. It is projected as SPL_ID at the very
    # end because the application's "spl_id" is the GUID.
    #
    # Active moiety is only available for the full FDA scope (SUM_SPL). The
    # CDER-CBER curated table (DGV_SUM_RX_SPL) does not carry the column, so
    # building it via LISTAGG is both unreliable (ORA-01489 on long lists) and
    # unnecessary — we simply omit it for that target.
    if base_table == BASE_TABLE_ALL:
        moiety_project = "s.ACT_MOIETY_NAMES as ACTIVE_MOIETY, s.ACT_MOIETY_UNIIS as ACTIVE_MOIETY_UNIIS,"
    else:
        moiety_project = "NULL as ACTIVE_MOIETY, NULL as ACTIVE_MOIETY_UNIIS,"

    # Late Materialization: Sort and page only the candidate SPL_IDs first in
    # `matched_keys`, avoiding PGA/temp-tablespace sort memory spills for 18 wide
    # text columns across tens of thousands of candidate rows. The wide columns
    # are joined back only for the 50 paged rows.
    sql = f"""
        WITH {text_cte_sql}matched_keys AS (
            SELECT s.SPL_ID,
                   COUNT(*) OVER () AS TOTAL_COUNT
            FROM {base_table} s
            WHERE {where_sql}
            {order_clause}
            {fetch_clause}
        )
        SELECT s.SET_ID, s.SPL_GUID as SPL_ID, s.PRODUCT_NAMES, s.PRODUCT_NORMD_GENERIC_NAMES as GENERIC_NAMES,
               s.AUTHOR_ORG_NORMD_NAME as MANUFACTURER, s.APPR_NUM, s.NDC_CODES, s.NDC3_CODES, s.EFF_TIME as REVISED_DATE,
               s.MARKET_CATEGORIES, s.DOCUMENT_TYPE, s.ACT_INGR_NAMES as ACTIVE_INGREDIENTS,
               s.DOSAGE_FORMS, s.ROUTES_OF_ADMINISTRATION as ROUTES, s.EPC,
               CASE WHEN EXISTS (SELECT 1 FROM druglabel.SUM_SPL_RLD rld WHERE rld.SPL_ID = s.SPL_ID AND UPPER(rld.RLD) = 'YES') THEN 1 ELSE 0 END as IS_RLD,
               k.TOTAL_COUNT,
               s.ACT_INGR_UNIIS as ACTIVE_UNIIS,
               {moiety_project}
               NULL as PLACEHOLDER
        FROM matched_keys k
        JOIN {base_table} s ON s.SPL_ID = k.SPL_ID
        {order_clause}
        """

    return sql.strip(), bag.params, warnings
