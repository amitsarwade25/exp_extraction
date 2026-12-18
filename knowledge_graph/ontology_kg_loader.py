"""Version-isolated loader. Run --dry-run before --load."""
import argparse, hashlib, json
from pathlib import Path
from collections import defaultdict, Counter
import pandas as pd
import rdflib as rdf
import ssl
import certifi

ROOT = Path(__file__).resolve().parent.parent
VERSION = 'integration_v3'

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p): return pd.read_csv(p).astype(object).where(lambda d: d.notna(), None).to_dict('records')
def require(ok, message):
    if not ok: raise ValueError(message)

def prepare(onto, prepared):
    freeze = json.loads((onto/'freeze_record.json').read_text())
    require(freeze['version']==VERSION and freeze['status']=='frozen','Wrong freeze version')
    names=['concepts.csv','relations.csv','evidence.csv','evidence_concepts.csv','metric_concept_mapping.csv','bank_ontology.ttl']
    hashes={Path(x['path']).name:x['sha256'] for x in freeze['file_hashes']['ontology_artifacts']}
    for n in names: require(sha(onto/n)==hashes[n],f'Hash mismatch: {n}')
    summary=json.loads((prepared/'preparation_summary.json').read_text())
    original=next(x['sha256'] for x in freeze['file_hashes']['inputs_and_code'] if x['path']=='extracted_data/extracted_all.csv')
    require(summary['input_sha256']==original,'Preparation input differs from freeze')
    nodes=defaultdict(dict); edges=defaultdict(dict)
    def node(label,id,props):
        require(id is not None and id!='','Missing node ID')
        nodes[label][id]={'id':id,'props':{**props,'kg_version':VERSION}}
    def edge(a,x,t,b,y,props=None):
        require(x in nodes[a] and y in nodes[b],f'Missing endpoint {a}:{x} -> {b}:{y}')
        props=props or {}; key=str(props.get('predicate',''))
        edges[a,t,b][x,y,key]={'a':x,'b':y,'key':key,'props':{**props,'kg_version':VERSION}}
    C=rows(onto/'concepts.csv'); E=rows(onto/'evidence.csv'); O=rows(prepared/'prepared_observations.csv'); M=rows(onto/'metric_concept_mapping.csv'); L=rows(onto/'evidence_concepts.csv')
    g=rdf.Graph().parse(onto/'bank_ontology.ttl',format='turtle')
    terms={str(s):str(o) for s,o in g.subject_objects(rdf.SKOS.prefLabel)}
    require(set(terms.values())=={c['term'] for c in C},'RDF concept mismatch')
    aliases=defaultdict(list)
    for s,o in g.subject_objects(rdf.SKOS.altLabel): aliases[str(s)].append(str(o))
    uris={v:k for k,v in terms.items()}
    for c in C: node('KGConcept',c['term'],{**c,'uri':uris[c['term']],'aliases':sorted(set(aliases[uris[c['term']]]))})
    for bank in sorted({e['company'] for e in E}|{o['bank'] for o in O}): node('KGCompany',bank,{'code':bank})
    for e in E:
        bank=e['company']; report=Path(e['source_file']).stem
        node('KGReport',report,{'bank':bank,'report_year':e['report_year'],'md_file':e['source_file'],'pdf_file':report+'.pdf'})
        node('KGEvidence',e['evidence_id'],e)
        edge('KGCompany',bank,'HAS_EVIDENCE','KGEvidence',e['evidence_id'])
        edge('KGEvidence',e['evidence_id'],'EXTRACTED_FROM','KGReport',report)
    for o in O:
        id=o['observation_id']; field=o['field']; fy=o['fiscal_year']
        node('KGMetric',field,{'name':field}); node('KGFiscalYear',fy,{'name':fy}); node('KGObservation',id,o)
        edge('KGCompany',o['bank'],'HAS_OBSERVATION','KGObservation',id)
        edge('KGObservation',id,'OF_METRIC','KGMetric',field)
        edge('KGObservation',id,'FOR_PERIOD','KGFiscalYear',fy)
        edge('KGObservation',id,'EXTRACTED_FROM','KGReport',o['report_id'])
    for o in O:
        for id in json.loads(o['derivation_input_ids']): edge('KGObservation',o['observation_id'],'DERIVED_FROM','KGObservation',id)
        if o['duplicate_of']: edge('KGObservation',o['observation_id'],'DUPLICATE_OF','KGObservation',o['duplicate_of'])
    for l in L: edge('KGEvidence',l['evidence_id'],'MENTIONS','KGConcept',l['concept'])
    for m in M:
        require(m['status']=='accepted','Unaccepted mapping')
        edge('KGMetric',m['metric'],'MAPS_TO','KGConcept',m['concept'],m)
    # RDF is authoritative; candidate CSV supplies supporting metadata only.
    meta=defaultdict(list)
    for r in rows(onto/'relations.csv'): meta[r['subject'],r['predicate'],r['object']].append(r)
    for s,p,o in g:
        if str(s) not in terms or str(o) not in terms: continue
        a,b=terms[str(s)],terms[str(o)]
        if p==rdf.RDFS.subClassOf: t='IS_A'; pred='isA'
        elif str(p).startswith(freeze['configuration']['namespace']): t='LEARNED_RELATION'; pred=str(p).split('#')[-1]
        else: continue
        matches=meta[a,pred,b]
        props={'predicate':pred,'rdf_predicate':str(p),'methods':sorted({str(r['method']) for r in matches}),'support':max((r['support'] for r in matches if r['support'] is not None),default=None)}
        edge('KGConcept',a,t,'KGConcept',b,props)
    expected={'KGConcept':1001,'KGEvidence':7248,'KGObservation':336,'KGMetric':41,'KGCompany':3,'KGReport':3}
    for label,n in expected.items(): require(len(nodes[label])==n,f'Wrong {label} count')
    for t,n in [('MENTIONS',19363),('IS_A',549),('MAPS_TO',13)]: require(sum(len(v) for k,v in edges.items() if k[1]==t)==n,f'Wrong {t} count')
    require(len(O)==len(nodes['KGObservation']) and len(E)==len(nodes['KGEvidence']) and len(L)==19363,'Duplicate input IDs')
    require(sum(o['is_primary']==True for o in O)==summary['primary'],'Primary count mismatch')
    require(sum(o['preparation_review']==True for o in O)==summary['preparation_review'],'Review count mismatch')
    manifest={'version':VERSION,'hashes':{n:sha(onto/n) for n in names},'freeze_sha256':sha(onto/'freeze_record.json'),'prepared_sha256':sha(prepared/'prepared_observations.csv'),'preparation_summary_sha256':sha(prepared/'preparation_summary.json'),'nodes':{k:len(v) for k,v in nodes.items()},'relationships':{'/'.join(k):len(v) for k,v in edges.items()}}
    return nodes,edges,manifest

def load(nodes,edges,manifest):
    import os
    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(ROOT/'.env')
    fingerprint=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
    context = ssl.create_default_context(
        cafile=certifi.where()
    )
    with GraphDatabase.driver(os.environ['NEO4J_URI'].replace("neo4j+s://", "neo4j://", 1), auth=(os.environ['NEO4J_USERNAME'], os.environ['NEO4J_PASSWORD']), ssl_context=context) as driver:
        driver.verify_connectivity()
        with driver.session(database=os.getenv('NEO4J_DATABASE','1cb51048')) as s:
            # Refuse to overwrite an existing version with different inputs.
            s.run('CREATE CONSTRAINT kg_manifest_version IF NOT EXISTS FOR (n:KGLoadManifest) REQUIRE n.kg_version IS UNIQUE').consume()
            rec=s.run('MERGE (n:KGLoadManifest {kg_version:$v}) ON CREATE SET n.fingerprint=$f, n.status="loading" RETURN n.fingerprint AS f',v=VERSION,f=fingerprint).single()
            require(rec['f']==fingerprint,'Version already exists with different input hashes')
            for label,data in nodes.items():
                s.run(f'CREATE CONSTRAINT {label.lower()}_version_id IF NOT EXISTS FOR (n:{label}) REQUIRE (n.kg_version,n.id) IS UNIQUE').consume()
                q=f'UNWIND $rows AS row MERGE (n:{label} {{kg_version:$v,id:row.id}}) SET n += row.props'
                batch(s,q,list(data.values()))
            for (a,t,b),data in edges.items():
                q=f'UNWIND $rows AS row MATCH (a:{a} {{kg_version:$v,id:row.a}}),(b:{b} {{kg_version:$v,id:row.b}}) MERGE (a)-[r:{t} {{kg_version:$v,edge_key:row.key}}]->(b) SET r += row.props'
                batch(s,q,list(data.values()))
            for label,data in nodes.items():
                count=s.run(f'MATCH (n:{label} {{kg_version:$v}}) RETURN count(n) AS n',v=VERSION).single()['n']; require(count==len(data),f'Post-load mismatch {label}: {count}')
            for (a,t,b),data in edges.items():
                count=s.run(f'MATCH (a:{a} {{kg_version:$v}})-[r:{t} {{kg_version:$v}}]->(b:{b} {{kg_version:$v}}) RETURN count(r) AS n',v=VERSION).single()['n']; require(count==len(data),f'Post-load mismatch {t}: {count}')
            s.run('MATCH (n:KGLoadManifest {kg_version:$v}) SET n.status="complete"',v=VERSION).consume()
    print('Graph load and count validation complete.')

def batch(s,q,data):
    for i in range(0,len(data),500): s.execute_write(lambda tx: tx.run(q,rows=data[i:i+500],v=VERSION).consume())

def main():
    p=argparse.ArgumentParser(); mode=p.add_mutually_exclusive_group(required=True); mode.add_argument('--dry-run',action='store_true'); mode.add_argument('--load',action='store_true'); p.add_argument('--ontology-dir',type=Path,default=ROOT/'extracted_data/ontology/integration_v3'); p.add_argument('--prepared-dir',type=Path,default=ROOT/'extracted_data/prepared'); a=p.parse_args()
    n,e,m=prepare(a.ontology_dir,a.prepared_dir); print(json.dumps(m,indent=2)); print('Preflight passed.')
    if a.load: load(n,e,m)
if __name__=='__main__': main()
