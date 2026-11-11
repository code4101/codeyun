"""经人工查证的姓名、机构名称；拼音不是身份凭据，不推测缩写和同名者。

作者映射必须带来源和适用论文范围。机构词典只负责名称翻译，不推断作者
当前雇主；翻译以论文署名为准。原始元信息与已有单篇映射始终保留。
"""
from copy import deepcopy
import re

AUTHORS = {
    'Daya Guo': ('郭达雅', 'https://sai.sysu.edu.cn/article/545'),
    'Peiyi Wang': ('王培懿', 'https://aclanthology.org/people/peiyi-wang/'),
    'Zhihong Shao': ('邵智宏', 'https://zhihongshao.github.io/'),
    'Runxin Xu': ('许润昕', 'https://runxinxu.github.io/aboutme/'),
}
INSTITUTIONS = {
    'Peking University': '北京大学', 'Tsinghua University': '清华大学',
    'Fudan University': '复旦大学', 'Zhejiang University': '浙江大学',
    'East China Normal University': '华东师范大学',
    'University of Science and Technology of China': '中国科学技术大学',
    'Shanghai Jiao Tong University': '上海交通大学', 'Shanghai Jiaotong University': '上海交通大学',
    'Xi’an Jiaotong University': '西安交通大学', 'Sun Yat-sen University': '中山大学',
    'The University of Hong Kong': '香港大学', 'Hong Kong Baptist University': '香港浸会大学',
    'National University of Singapore': '新加坡国立大学',
    'University of California, Berkeley': '加利福尼亚大学伯克利分校',
    'Carnegie Mellon University': '卡内基梅隆大学', 'CMU': '卡内基梅隆大学',
    'MIT': '麻省理工学院', 'Stanford University': '斯坦福大学',
    'The Ohio State University': '俄亥俄州立大学', 'Northwestern University': '西北大学（美国）',
    'Duke University': '杜克大学', 'UMass Amherst': '马萨诸塞大学阿默斯特分校',
    'University of Oxford': '牛津大学', 'University of Edinburgh': '爱丁堡大学',
    'University of Waterloo': '滑铁卢大学', 'The University of Tokyo': '东京大学',
    'Université de Montréal': '蒙特利尔大学', 'Polytechnique Montréal': '蒙特利尔理工学院',
    'École de Technologie Supérieure': '高等技术学院（蒙特利尔）',
    'MBZUAI': '穆罕默德·本·扎耶德人工智能大学',
    'Mila - Quebec AI Institute': 'Mila—魁北克人工智能研究所',
    'Shanghai AI Laboratory': '上海人工智能实验室',
    'Tongyi Lab, Alibaba Group': '阿里巴巴集团通义实验室',
    'Alibaba Token Hub , Alibaba Group': '阿里巴巴集团 Alibaba Token Hub',
    'DeepSeek-AI, Beijing, China': '深度求索（中国北京）',
    'DeepSeek-AI': '深度求索', 'DeepSeek AI': '深度求索', 'DeepSeek': '深度求索',
    'National Key Laboratory for Multimedia Information Processing, Peking University': '北京大学多媒体信息处理全国重点实验室',
    'State Key Laboratory of Multimedia Information Processing,School of Computer Science, Peking University': '北京大学计算机学院·多媒体信息处理全国重点实验室',
    'Independent': '独立研究者', 'Salesforce Research': 'Salesforce 研究院',
    'Beijing Zhongguancun Academy': '北京中关村学院',
}
INVALID_AFFILIATIONS = {'Hao Zhu', 'Ruslan Salakhutdinov', 'Kiyoharu Aizawa , Toshihiko Yamasaki',
    'Ming Chong Lim 1 1 footnotemark: 1', 'Shota Onohara , Hiromasa Yamanishi , Mashiro Toyooka , Kunato Nishina , Ryoma Maeda',
    'Yapei Chang , Mazin Nadaf , Mohit Iyyer'}


def institution_name(original: str) -> str | None:
    name = original.strip()
    if name in INVALID_AFFILIATIONS or name.startswith(('http://', 'https://', '{')):
        return None
    name = re.sub(r'https?://\S+|\{[^}]+\}@\S+|\S+@\S+', '', name).strip()
    if not name: return None
    if name in INSTITUTIONS: return INSTITUTIONS[name]
    # Some PDF parsers merge several affiliations. Translate longest names once.
    pattern = '|'.join(re.escape(k) for k in sorted(INSTITUTIONS, key=len, reverse=True))
    return re.sub(r'(?<![A-Za-z])(?:' + pattern + r')(?![A-Za-z])', lambda m: INSTITUTIONS[m[0]], name)


def people_for_paper(key: str, authors: list[str], affiliations: list[str], existing: dict | None) -> dict:
    result = deepcopy(existing or {})
    result.setdefault('authors', {})
    result.setdefault('affiliations', {})
    if key.startswith('deepseek-'):
        for name in authors:
            # Full spelling only; initials such as R. X. Xu stay as written.
            match = AUTHORS.get(name)
            if match:
                zh, url = match
                result['authors'][name] = {'zh': zh, 'url': url, 'checked': '2026-11-11',
                    'basis': '作者主页／高校官网／ACL 作者档案，并核对 DeepSeek 研究关联'}
    for original in affiliations:
        translated = institution_name(original)
        if translated and translated != original:
            result['affiliations'][original] = translated
    return result
