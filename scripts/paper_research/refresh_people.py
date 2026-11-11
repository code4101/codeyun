"""把已核实的姓名、机构词典刷新到论文派生缓存；不联网猜测人名。"""
from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import xlproject.loadenv
from backend.core.paper_research.paper_library import papers,paper_dir
from backend.core.paper_research.people import people_for_paper,institution_name

def refresh():
    count=0
    for key in papers():
        src=paper_dir(key)/'sources'
        meta_path=src/'paper.meta.json'
        if not meta_path.exists():continue
        meta=json.loads(meta_path.read_text('utf-8'))
        docpath=src/'paper_html/doc.json'
        doc=json.loads(docpath.read_text('utf-8')) if docpath.exists() else {}
        affiliations=doc.get('affiliations_original',doc.get('affiliations',[]))
        path=src/'paper_people.json'
        existing=json.loads(path.read_text('utf-8')) if path.exists() else {}
        people=people_for_paper(key,meta.get('authors',[]),affiliations,existing)
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(people,ensure_ascii=False,indent=2),'utf-8');tmp.replace(path)
        cleaned=[name for name in affiliations if institution_name(name) is not None]
        if docpath.exists() and cleaned!=doc.get('affiliations',[]):
            doc.setdefault('affiliations_original',affiliations)
            doc['affiliations']=cleaned
            tmp=docpath.with_suffix('.tmp');tmp.write_text(json.dumps(doc,ensure_ascii=False),'utf-8');tmp.replace(docpath)
        if any(v.get('zh') for v in people['authors'].values()):count+=1
    print('已刷新作者与机构映射；有中文作者的论文：',count)
    from backend.core.paper_research.discovery import rebuild_discovery_cache
    rebuild_discovery_cache()

if __name__=='__main__':refresh()
