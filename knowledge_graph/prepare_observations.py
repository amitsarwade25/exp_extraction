"""Prepare observations without changing the frozen extraction input."""
import hashlib
import json
from pathlib import Path
import pandas as pd
from scripts.kpi_dictionary import DERIVED

ROOT = Path(__file__).resolve().parents[1]


def prepare(path, out):
    d = pd.read_csv(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    d['observation_id'] = [f'obs_{digest[:16]}_{i:04d}' for i in range(len(d))]
    d['bank'] = d.company.str.replace(r'_CONSOLIDATED$', '', regex=True)
    d['original_source_file'] = d.source_file
    d['provenance_status'] = 'original'
    for _, g in d.groupby(['company','basis']):
        sources = g.source_file.dropna().unique()
        missing = g.index[g.source_file.isna()]
        d.loc[missing, 'provenance_status'] = 'missing'
        if len(sources) == 1:
            d.loc[missing, 'source_file'] = sources[0]
            d.loc[missing, 'provenance_status'] = 'recovered_report_level'
    d['report_id'] = d.source_file.fillna('').map(lambda s: Path(s).stem if s else '')
    d['normalized_unit'] = d.unit.replace({'percent':'%', 'thousand':'crore'})
    d['normalized_value'] = d.value
    money = d.unit.isin(['thousand','crore'])
    d.loc[money,'normalized_value'] = d.loc[money,'value_crore']
    d['metric_variant'] = 'unspecified'
    for i,r in d.iterrows():
        label = str(r.matched_label).lower()
        if r.field == 'net_profit' and r.basis == 'consolidated':
            if 'before' in label and 'associates' in label:
                d.at[i,'metric_variant'] = 'before_associates_and_minority_interest'
            elif 'before deducting minority interest' in label:
                d.at[i,'metric_variant'] = 'before_minority_interest'
            elif 'attributable to the group' in label or 'net profit for the group' in label:
                d.at[i,'metric_variant'] = 'attributable_to_group'
        if r.field in ('provision_coverage_ratio','pcr_excl_auca','pcr_incl_auca'):
            if 'excluding auca' in label: d.at[i,'metric_variant'] = 'excluding_auca'
            elif 'including auca' in label: d.at[i,'metric_variant'] = 'including_auca'
    d['is_primary'] = False
    d['is_duplicate'] = False
    d['has_conflict'] = False
    d['duplicate_of'] = ''
    d['preparation_review'] = d.needs_review.fillna(True).astype(bool)
    keys = ['company','fiscal_year','basis','field','metric_variant']
    def rank(i):
        r = d.loc[i]
        return ({'table_lookup':0,'text_regex':1,'derived':2}.get(r.method,3), bool(r.needs_review), -float(r.statement_score) if pd.notna(r.statement_score) else float('inf'), pd.isna(r.source_file), i)
    for _,g in d.groupby(keys,dropna=False):
        ordered = sorted(g.index,key=rank)
        d.at[ordered[0],'is_primary'] = True
        signatures = {}
        for i in ordered:
            r = d.loc[i]
            sig = (r.normalized_unit,r.normalized_value)
            if pd.notna(r.normalized_value) and sig in signatures:
                d.at[i,'is_duplicate'] = True
                d.at[i,'duplicate_of'] = d.at[signatures[sig],'observation_id']
            else: signatures[sig] = i
        if len(signatures)>1:
            d.loc[g.index,'has_conflict'] = True
            d.loc[g.index,'preparation_review'] = True
    d['derivation_formula'] = ''
    d['derivation_input_ids'] = '[]'
    d['derivation_trace'] = '[]'
    d['derivation_status'] = 'not_derived'
    # Replay the original algorithm on non-derived inputs, including its local intermediate calculations.
    for _,g in d.groupby(['company','basis','fiscal_year']):
        base = g[g.method!='derived']
        local = {}
        def get(field):
            rows = base[base.field==field]
            if rows.empty or len(rows[['value','unit']].drop_duplicates())!=1: return None
            r = rows.iloc[0]
            value = r.value if r.unit in ('percent','rupees') else r.value_crore
            if pd.isna(value): return None
            return (float(value),[r.observation_id],[])
        for field,(formula,unit,needs,fn) in DERIVED.items():
            targets = g[(g.method=='derived') & (g.field==field)]
            inputs = {n:local[n] if n in local else get(n) for n in needs}
            result = None
            if all(v is not None for v in inputs.values()):
                try:
                    value = round(fn({n:v[0] for n,v in inputs.items()}),2)
                    ids = sorted({i for v in inputs.values() for i in v[1]})
                    trace = [step for v in inputs.values() for step in v[2]]
                    trace.append({'field':field,'formula':formula,'inputs':{n:v[0] for n,v in inputs.items()},'value':value})
                    result = (value,ids,trace)
                    local[field] = result
                except (ZeroDivisionError,TypeError): pass
            for i,r in targets.iterrows():
                d.at[i,'derivation_formula'] = formula
                if result is not None and abs(result[0]-r.value)<1e-8 and unit==r.unit:
                    d.at[i,'derivation_status'] = 'reconstructed_match'
                    d.at[i,'derivation_input_ids'] = json.dumps(result[1])
                    d.at[i,'derivation_trace'] = json.dumps(result[2])
                    if d.loc[d.observation_id.isin(result[1]),'preparation_review'].any(): d.at[i,'preparation_review'] = True
                else:
                    d.at[i,'derivation_status'] = 'unverified'
                    d.at[i,'preparation_review'] = True
    assert len(d)==len(pd.read_csv(path)) and d.observation_id.is_unique
    assert d.groupby(keys,dropna=False).is_primary.sum().eq(1).all()
    out.mkdir(parents=True,exist_ok=True)
    d.to_csv(out/'prepared_observations.csv',index=False)
    summary = {'input_sha256':digest,'records':len(d),'primary':int(d.is_primary.sum()),'duplicates':int(d.is_duplicate.sum()),'conflict_records':int(d.has_conflict.sum()),'provenance':d.provenance_status.value_counts().to_dict(),'derivation':d.derivation_status.value_counts().to_dict(),'preparation_review':int(d.preparation_review.sum())}
    (out/'preparation_summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2))

if __name__=='__main__':
    prepare(ROOT/'extracted_data'/'extracted_all.csv',ROOT/'extracted_data'/'prepared')
