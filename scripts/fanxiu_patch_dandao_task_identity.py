"""Keep the alchemy task book recognizable in single- and dual-tab periods."""
from pathlib import Path
import json
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / 'xlproject' / 'src'))
import xlproject.loadenv  # noqa: F401,E402

from backend.core.fanxiu.data_annotation.storage import (
    data_annotation_asset_tree_path, resolve_data_annotation_scene_node_id,
    update_data_annotation_asset_tree,
)
from backend.core.temp_paths import codeyun_temp_root


def main():
    path = data_annotation_asset_tree_path('30b82d72-8a76-4a74-be4b-4fc1591c6ce2')
    backup = codeyun_temp_root('resource-ranking-e459') / 'asset-tree.before-598.json'

    def update(tree):
        node_id = resolve_data_annotation_scene_node_id(tree, 598)

        def visit(nodes):
            for node in nodes:
                if node.get('id') == node_id:
                    shapes = {shape['title']: shape for shape in node['shapes']}
                    # The score ladder is absent in this live period. Its tab
                    # remains an action for periods that expose it, not identity.
                    shapes['积分页签'].update(isSceneIdentity=False, sceneIdentityRole='off')
                    shapes['积分页签']['description'] = '仅双任务书页存在；不得作为所有丹道任务页的必需身份。'
                    shapes['任务标题'].update(
                        x=.11, y=.078, w=.15, h=.043,
                        isSceneIdentity=True, sceneIdentityRole='required',
                        imageMatchRole='required', ocrMatchRole='off', ocrEnabled=False,
                        description='任务书美术标题OCR不稳定；小图避开领角标，与炼制文字联合识别。')
                    return True
                if visit(node.get('children') or []):
                    return True
            return False

        if not visit(tree):
            raise RuntimeError('缺少丹道任务书资产')
        return True

    result = update_data_annotation_asset_tree(
        path, update, before_write=lambda: shutil.copy2(path, backup) if not backup.exists() else None)
    print(json.dumps(dict(revision=result.revision, backup=str(backup)), ensure_ascii=False))


if __name__ == '__main__':
    main()
