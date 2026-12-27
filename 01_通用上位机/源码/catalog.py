"ZH: 离线工作台的只读、数据驱动目录。没有驱动程序导入。\n\nEN: Read-only, data-driven catalogue for the offline workbench. No driver imports."
from pathlib import Path
import json
import re
import sys

BASE = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
COLOR_KEYS = 'bg panel nav top border text weak accent onAccent selected ok warn error status onStatus'.split()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def load_themes():
    themes = {}
    for path in sorted((BASE/'01_通用上位机'/'主题').glob('*.json')):
        t = read(path)
        check(t['schema'] == 1 and t['id'] == path.stem and t['id'] != 'system', str(path))
        check(t['kind'] in ('dark','light','hc-dark','hc-light'), '主题类型')
        check(all(re.fullmatch('#[a-fA-F0-9]{6}', t['colors'].get(k,'')) for k in COLOR_KEYS), t['name'])
        themes[t['id']] = t
    check({'graphite','paper'} <= set(themes), '默认主题缺失')
    return themes


def compose(p, boards, schemes):
    check(p.get('schema') == 1 and p.get('source') == 'simulation', '仅支持离线预览')
    board = boards[p['board_id'], p['revision']]
    scheme = schemes[p['scheme_id'], p['scheme_version']]
    check(board['hardware_writes'] is False and board['schema'] == scheme['schema'] == 1, '非法板型')
    check(scheme['scheme_id'] in board['schemes'] and p['map_id'] in board['map_ids'], '方案不匹配')
    check(scheme['quantity'] == 'resistance' and scheme['output'] == 'R16','物理量或编码不匹配')
    check(set(board['directions']) in ({'FWD'},{'FWD','REV'}), '方向错误')
    r, c = p['rows'], p['cols']
    check(all(type(k) is int and 1 <= k <= 127 for k in [r,c]), '尺寸错误')
    check(board['geometry'] in (None,[r,c]), '尺寸不匹配')
    key = p['wiring']
    if key == 'fixed':
        check(board['geometry'] == [r,c] and board['directions']==['FWD'], '非固定板')
        # For L1 the real FPC pins are documented separately. No invented reversible pins. | ZH: 对于 L1，真实的 FPC 引脚单独记录。没有发明可逆的销钉。
        rows, cols = [None]*r, [None]*c
        check(r+c == board['ports'], '固定板引线数异常')
    else:
        check(board['geometry'] is None, '固定板不能改接线')
        if key == 'even_odd':
            cfg = dict(rows=list(range(0,2*r,2)), cols=list(range(1,2*c+1,2)))
        else:
            check(re.fullmatch(r'[a-zA-Z0-9_-]+', key), '接线档案名称非法')
            cfg = read(BASE/'02_通信与协议'/'examples'/'profiles'/(key+'.json'))
        rows, cols = cfg['rows'],cfg['cols']
        pins = rows+cols
        check(len(rows)==r and len(cols)==c and len(set(pins))==r+c, '接线数目或互斥错误')
        check(all(type(k) is int and 0 <= k < board['ports'] for k in pins), '端口越界')
        check(len(pins)==board['ports'] or cfg.get('unused_physically_open') is True, '开路未确认')
    return dict(p, board=board, scheme=scheme, rp=rows, cp=cols)


def load_catalog():
    boards, schemes, profiles = {}, {}, {}
    for path in sorted((BASE/'03_板卡').rglob('*.json')):
        if path.name != 'board.json' and path.parent.name != 'SIM':
            continue
        board = read(path)
        key = board['board_id'], board['revision']
        check(key not in boards, '板卡重复')
        boards[key] = board
    for path in sorted((BASE/'04_读出方案').glob('*.json')):
        scheme = read(path)
        key = scheme['scheme_id'],scheme['version']
        check(key not in schemes, '读出方案重复')
        schemes[key] = scheme
    for path in sorted((BASE/'05_配置组合').glob('*.json')):
        p = read(path)
        check(path.stem == p['id'] and p['id'] not in profiles, '配置编号重复')
        profiles[p['id']] = compose(p,boards,schemes)
    check(profiles, '配置为空')
    return profiles
