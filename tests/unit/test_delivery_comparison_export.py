import hashlib
import json
import sqlite3
import pytest
from eval.delivery_comparison_export import canonical,export,UNITS


def test_export_requires_all_receipts_and_hides_arm_cost_and_trace(tmp_path):
    w=tmp_path/'work';w.mkdir();r={'case_hashes':{}}
    for case in ('D','V1','V2'):
        normal={'case_id':case,'rules':{'classification':'synthetic'}}
        (w/case).mkdir();(w/case/'input.json').write_bytes(canonical(normal))
        r['case_hashes'][case]=hashlib.sha256(canonical(normal)).hexdigest()
    rubric=tmp_path/'rubric.json';rubric.write_bytes(canonical(r))
    freeze={'scoring_sha256':hashlib.sha256(rubric.read_bytes()).hexdigest()}
    (w/'freeze.json').write_bytes(canonical(freeze));fh=hashlib.sha256(canonical(freeze)).hexdigest()
    ledger=tmp_path/'ledger.sqlite';db=sqlite3.connect(ledger)
    db.execute('CREATE TABLE comparison_results(unit,run_id,complete,receipt_sha256)')
    for i,u in enumerate(UNITS):
        folder=w/'runs'/u;folder.mkdir(parents=True)
        result={'run_id':str(i),'complete':i!=0,'requirements':[{'id':'R1'}],
            'analysis_items':[],'events':['SECRET_ARM_TRACE'],'cost':'SECRET_COST'}
        (folder/'result.json').write_bytes(canonical(result))
        (folder/'manifest.json').write_bytes(canonical({'comparison_freeze':fh}))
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
    db.close()
