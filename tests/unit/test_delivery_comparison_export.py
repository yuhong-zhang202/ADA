import hashlib
import json
import sqlite3
import pytest
from eval.delivery_comparison_export import canonical,export,UNITS,REQUIREMENT_TEXT,REQUIREMENT_LIST,check_candidates


def test_export_requires_all_receipts_and_hides_arm_cost_and_trace(tmp_path):
    w=tmp_path/'work';w.mkdir();r={'case_hashes':{},'version':'v1','classification':'evaluation_only',
        'common_criteria':[],'case_extensions':{'D':{},'V1':{},'V2':{}},'judgment':{k:'rule' for k in ('errors','quality_pass','status','evidence','incomplete_runs')}}
    for case in ('D','V1','V2'):
        normal={'case_id':case,'version':'v1','classification':'synthetic','base_source_version':'h',
            'clauses':[{'id':'S1','text':'text'}],'rules':{'version':'v1','classification':'synthetic',
            'as_of':'today','actor':{'id':'a','role':'r','scope':[],'version':'v1'},'facts':[],
            'limits':{'alignment_rounds':2,'freshness_hours':24},'required_departments':[]}}
        (w/case).mkdir();(w/case/'input.json').write_bytes(canonical(normal))
        r['case_hashes'][case]=hashlib.sha256(canonical(normal)).hexdigest()
    rubric=tmp_path/'rubric.json';rubric.write_bytes(canonical(r))
    freeze={'scoring_sha256':hashlib.sha256(rubric.read_bytes()).hexdigest()}
    (w/'freeze.json').write_bytes(canonical(freeze));fh=hashlib.sha256(canonical(freeze)).hexdigest()
    ledger=tmp_path/'ledger.sqlite';db=sqlite3.connect(ledger)
    db.execute('CREATE TABLE comparison_results(unit,run_id,complete,receipt_sha256)')
    db.execute('CREATE TABLE runs(id,manifest)')
    for i,u in enumerate(UNITS):
        folder=w/'runs'/u;folder.mkdir(parents=True)
        requirement={**{k:'text' for k in REQUIREMENT_TEXT},**{k:['text'] for k in REQUIREMENT_LIST}}
        result={'run_id':str(i),'complete':i!=0,'requirements':[requirement],
            'analysis_items':[],'events':['SECRET_ARM_TRACE'],'cost':'SECRET_COST'}
        if i==0:
            result.pop('requirements');result.pop('analysis_items')
        (folder/'result.json').write_bytes(canonical(result))
        (folder/'manifest.json').write_bytes(canonical({'comparison_freeze':fh}))
        db.execute('INSERT INTO runs VALUES(?,?)',(str(i),json.dumps({'comparison_freeze':fh})))
        db.execute('INSERT INTO comparison_results VALUES(?,?,?,?)',(u,str(i),int(i!=0),hashlib.sha256(canonical(result)).hexdigest()))
    db.commit()
    out=tmp_path/'blind';mapping=export(w,ledger,rubric,out,17)
    assert set(mapping.values())==set(UNITS)
    for label,unit in mapping.items():
        text=(out/(label+'.json')).read_text();value=json.loads(text)
        assert unit not in text and 'SECRET_' not in text
        if unit==UNITS[0]:assert value['requirements']==[] and not value['complete']
    db.execute('DELETE FROM comparison_results WHERE unit=?',(UNITS[0],));db.commit()
    with pytest.raises(ValueError,match='terminal_receipt_or_freeze_mismatch'):
        export(w,ledger,rubric,tmp_path/'rejected',19)
    assert not (tmp_path/'rejected').exists()
    # Mutating local freeze/manifest together cannot replace the trusted ledger binding.
    (w/'runs'/UNITS[1]/'manifest.json').write_bytes(canonical({'comparison_freeze':'b'*64}))
    db.execute('INSERT INTO comparison_results VALUES(?,?,?,?)',(UNITS[0],'0',0,
        hashlib.sha256((w/'runs'/UNITS[0]/'result.json').read_bytes()).hexdigest()));db.commit()
    with pytest.raises(ValueError,match='terminal_receipt_or_freeze_mismatch'):
        export(w,ledger,rubric,tmp_path/'bad-freeze',19)
    result=json.loads((w/'runs'/UNITS[0]/'result.json').read_bytes());result['complete']='0'
    (w/'runs'/UNITS[0]/'result.json').write_bytes(canonical(result))
    db.execute('UPDATE comparison_results SET receipt_sha256=? WHERE unit=?',
        (hashlib.sha256(canonical(result)).hexdigest(),UNITS[0]));db.commit()
    with pytest.raises(ValueError,match='completion_must_be_boolean'):
        export(w,ledger,rubric,tmp_path/'string-completion',19)
    db.close()


def test_nested_execution_metadata_or_unknown_fields_are_rejected():
    good={**{k:'text' for k in REQUIREMENT_TEXT},**{k:['text'] for k in REQUIREMENT_LIST}}
    check_candidates([good],[])
    with pytest.raises(ValueError,match='unexpected_candidate'):
        check_candidates([dict(good,trace={'arm':'C'})],[])
    with pytest.raises(ValueError,match='unexpected_candidate'):
        check_candidates([dict(good,acceptance=[{'cost':12}])],[])
    with pytest.raises(ValueError,match='unexpected_analysis'):
        check_candidates([good],[{'id':'A1','clause_id':'S1','kind':'decision','text':'x','arm':'B'}])


def test_sequence_or_unknown_metadata_cannot_hide_in_normal_or_rubric():
    from eval.delivery_comparison_export import no_execution_metadata,check_normal,check_blind_rubric
    with pytest.raises(ValueError,match='execution_metadata'):
        no_execution_metadata({'facts':[{'sequence':123}]})
    with pytest.raises(ValueError,match='unexpected_business'):
        check_normal({'some_unrecognized_metadata':123})
    with pytest.raises(ValueError,match='unexpected_business'):
        check_blind_rubric({'version':'v1','classification':'eval','common_criteria':[],
            'case_extensions':{'D':{},'V1':{},'V2':{'K11':{'sequence':3}}},'judgment':{}})
