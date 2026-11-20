"""补齐论文库中文标题、摘要，沿用系统已配置的官方 OpenAI，断点续跑。"""
from pathlib import Path
import sys,json,re
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import xlproject.loadenv
import httpx
import pymupdf
from sqlmodel import Session
from backend.db import engine
from backend.core.ai.system_resources import resolve_system_ai_resource
from backend.core.paper_research.discovery import build_discovery_catalog
from backend.core.paper_research.papers import sources
from backend.core.paper_research.settings import get_settings

def main():
    with Session(engine) as session:
        config=resolve_system_ai_resource(session=session,provider_id='custom-openai')
    path=get_settings().data_dir/'discovery-translations.json'
    saved=json.loads(path.read_text('utf-8')) if path.exists() else {}
    jobs=[]
    for p in build_discovery_catalog()['items']:
        abstract=p.get('abstract') or ''
        if p['mine'] and not p.get('abstract_zh') and not abstract:
            with pymupdf.open(sources(p['id'])/'paper.pdf') as pdf:
                text='\n'.join(pdf[i].get_text() for i in range(min(2,len(pdf))))
            m=re.search(r'\bAbstract\b[:\s]*(.+?)(?:\n\s*1[.\s]+Introduction|\n\s*Introduction)',text,re.S|re.I)
            abstract=m[1].strip() if m else ''
        if not p.get('title_zh') or (abstract and not p.get('abstract_zh')):
            jobs.append({'id':p['id'],'title':p['title'],'abstract':abstract[:9000]})
    def translate(batch):
        with httpx.Client(timeout=httpx.Timeout(240,connect=20),trust_env=True) as client:
            r=client.post(config['base_url'].rstrip('/')+'/chat/completions',headers={'Authorization':'Bearer '+config['api_key']},json={'model':'gpt-6-luna','messages':[{'role':'user','content':'将以下论文标题、摘要忠实翻译为简体中文。保留模型名；不得补充原文没有的信息。摘要为空则abstract_zh为空。仅返回JSON数组，每项id,title_zh,abstract_zh。\n'+json.dumps(batch,ensure_ascii=False)}]})
            r.raise_for_status(); text=r.json()['choices'][0]['message']['content']; text=re.sub(r'^```(?:json)?\s*|\s*```$','',text.strip())
            result=json.loads(text)
            if {p['id'] for p in result}!={p['id'] for p in batch}:raise ValueError('翻译返回标识不一致')
            return result
    print('待翻译',len(jobs),flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures=[pool.submit(translate,jobs[i:i+12]) for i in range(0,len(jobs),12)]
        for future in as_completed(futures):
            for p in future.result():saved[p['id']]={k:p.get(k,'') for k in ('title_zh','abstract_zh')}
            temp=path.with_suffix('.tmp');temp.write_text(json.dumps(saved,ensure_ascii=False),'utf-8');temp.replace(path)
            print('完成',len(saved),flush=True)
    from backend.core.paper_research.discovery import rebuild_discovery_cache
    rebuild_discovery_cache()

if __name__=='__main__':main()
