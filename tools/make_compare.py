#!/usr/bin/env python3
"""おすすめBTOの部品を全部取り出し、自作した場合の価格と比べるためのデータを作る(2026-12-19)。

使い方(リポジトリの直下で):
  python tools/make_compare.py              # data/self_build/compare.json と調査リストを作り直す
  python tools/make_compare.py --missing    # 調査リストを「いまの価格がない部品」だけにする

- 部品は config.json に載っているおすすめBTO(=サイトのおすすめBTOのページ)の構成データ(presets/)から全部取り出す。
- 部品ごとに「枠(slot)」を決める。BTOが型番を書いている部品は、その製品(指定品)。型番がない部品は、
  条件に合う製品の最安(相当品)。同じ枠は、複数のBTOで共有する。
- 価格は data/prices.json(パーツ価格のページと同じデータ)と data/self_build/prices.json(マザーボード・電源・OS・相当品)。
  枠ごとに候補の製品を並べ、ページでは候補の「いまの価格」(在庫ありの最新の日の最安)のうち一番安いものを使う。
- 調査が要る部品(価格データに候補がない、または --missing でいまの価格がない)は _dev/compare_research_products.csv に書き出す。
  GPT への依頼文は _dev/gpt_compare_research.md。結果のCSVを data/incoming/ に置くと、自動で価格データに入る。
- 自動の判定で合わない部品は data/self_build/overrides.json で直す(BTOのID → 部品の種類 → 枠のキー)。
"""
import argparse, csv, json, re, sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data' / 'self_build' / 'compare.json'
RESEARCH = ROOT / '_dev' / 'compare_research_products.csv'
OVERRIDES = ROOT / 'data' / 'self_build' / 'overrides.json'
WINDOW_DAYS = 21          # パーツ価格のページと同じ:データ全体の最新日から21日以内の価格だけを「いまの価格」に使う
ORDER = ['CPU', 'CPUクーラー', 'マザーボード', 'メモリ', 'GPU', 'SSD', '電源', 'ケース', 'OS']
TWO_SIZES = {'RTX 5060 Ti', 'RX 9060 XT'}   # VRAM 8GB と 16GB を分けるチップ


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')


def tidy(s):
    s = (s or '').replace('（', '(').replace('）', ')').replace('／', '/').replace('　', ' ')
    return re.sub(r'\s+', ' ', s).strip()


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


# ---------- 価格データ ----------
def price_sets():
    sets = []
    for p in (ROOT / 'data' / 'prices.json', ROOT / 'data' / 'self_build' / 'prices.json'):
        if p.exists():
            sets.append(load(p))
    prods, obs = {}, []
    for d in sets:
        for x in d['products']:
            prods[x['id']] = x
        obs += d['observations']
    return prods, obs


def now_prices(obs):
    """製品ごとの「いまの価格」(パーツ価格のページと同じ決め方)"""
    if not obs:
        return {}
    last = max(o['date'] for o in obs)
    t_last = datetime.fromisoformat(last)
    by = {}
    for o in obs:
        by.setdefault(o['id'], {}).setdefault(o['date'], []).append(o)
    out = {}
    for pid, days in by.items():
        for d in sorted(days, reverse=True):
            os_ = days[d]
            if not any(o['status'] != '未確認' for o in os_):
                continue
            if (t_last - datetime.fromisoformat(d)).days > WINDOW_DAYS:
                break
            ok = [o for o in os_ if o['status'] == '購入可' and o['price']]
            if ok:
                out[pid] = {'price': min(o['price'] for o in ok), 'date': d}
            break
    return out


# ---------- 部品の文字から枠を決める ----------
CPU_RE = re.compile(r'(Ryzen \d \d{4}X3D|Ryzen \d \d{4}X?|Core Ultra \d \d{3}K?F?(?: Plus)?|Core i\d-\d{5}K?F?)', re.I)
CHIP_RE = re.compile(r'(RTX\s?\d{4}(?:\s?Ti)?|RX\s?\d{4}(?:\s?XT)?(?:\s?GRE)?)', re.I)
# 価格データの CPUクーラーの製品名 → BTOの書き方
COOLER_ALIAS = [
    (r'RT400', 'PCCOOLER CPS RT400'), (r'DA360\s*V2', 'PCCOOLER CPS DA360 V2 ARGB'), (r'AK400', 'DeepCool AK400'),
    (r'Hyper\s*212\s*3DHP', 'Cooler Master Hyper 212 3DHP'), (r'RT620\s*PRO', 'PCCOOLER CPS RT620 PRO'),
]
# 型番の書いていない空冷:価格データにある 120mm シングルタワーのどれか(一番安いもの)を相当品とする
AIR_BASIC = ['DeepCool AK400', 'PCCOOLER CPS RT400', 'Thermalright Assassin X 120 Refined SE', 'DeepCool AG400 G2']
# マザーボードと電源の行は、PC構成シートの目安の価格にも使う(make_price_map.py が data/price_map.json に書き出し、シートが JavaScript の正規表現として読む)
# BTOの書き方 → 指定品の製品ID(マザーボード・電源・ケース・クーラーで、価格データの名前と書き方が違うもの)
EXACT = [
    ('マザーボード', r'ASRock製\s*B850(?![A-Z0-9])|B850\s*Rock[\s-]*Wi-?Fi', 'mb-asrock-b850-rock-wifi7', 'ASRock B850 Rock WiFi7'),   # FRONTIER AB850 のボード(運営者の確認、2026-12-19)
    ('マザーボード', r'PRO\s*B860-S01|MSI製\s*B860(?![A-Z0-9])|B860\s*GAMING\s*PLUS[\s-]*Wi-?Fi', 'mb-msi-b860-gaming-plus-wifi', 'MSI B860 GAMING PLUS WIFI'),   # FRONTIER の Intel 機のボードは MSI PRO B860-S01 WIFI(販売ページの表記、2026-12-20)。市販されていないので、M.2(5.0 x4・4.0 x4・4.0 x2)・PCIe・5GbE の構成が同じ B860 GAMING PLUS WIFI で比べる。同じ構成の PRO B860-P WIFI は 12/20 に3店とも在庫なし
    ('マザーボード', r'ASRock\s*B550M[\s-]*Wi-?Fi|^B550M[\s-]*Wi-?Fi', 'mb-asrock-b550m-wifi', 'ASRock B550M WiFi'),
    ('マザーボード', r'PRIME\s*B550M-A[\s-]*Wi-?Fi\s*II', 'mb-asus-prime-b550m-a-wifi-ii', 'ASUS PRIME B550M-A WIFI II'),
    ('マザーボード', r'B650M\s*Pro\s*X3D[\s-]*Wi-?Fi', 'mb-asrock-b650m-pro-x3d-wifi', 'ASRock B650M Pro X3D WiFi'),
    ('マザーボード', r'TUF\s*GAMING\s*B850-?PLUS[\s-]*Wi-?Fi', 'mb-asus-tuf-gaming-b850-plus-wifi', 'ASUS TUF GAMING B850-PLUS WIFI'),
    ('マザーボード', r'B650\s*GAMING\s*PLUS[\s-]*Wi-?Fi', 'mb-msi-b650-gaming-plus-wifi', 'MSI B650 GAMING PLUS WIFI'),
    ('マザーボード', r'B550\s*GAMING\s*PLUS(?![\s-]*Wi-?Fi)', 'mb-msi-mpg-b550-gaming-plus', 'MSI MPG B550 GAMING PLUS'),
    ('マザーボード', r'B550-?A\s*PRO', 'mb-msi-b550-a-pro', 'MSI B550-A PRO'),
    ('マザーボード', r'B850M\s*Rock[\s-]*Wi-?Fi', 'mb-asrock-b850m-rock-wifi', 'ASRock B850M Rock WIFI'),
    ('電源', r'CGRBA-?650', 'psu-cougar-cgrba-650', 'Cougar CGRBA650(650W 80PLUS BRONZE)'),
    ('電源', r'CGRVG-?750', 'psu-cougar-cgrvg-750', 'Cougar CGRVG-750(750W 80PLUS BRONZE)'),
    ('電源', r'GR\s*850|GDN-?850', 'psu-cougar-gr-850', 'COUGAR GR 850(CGR GDN-850、850W 80PLUS GOLD)'),
    ('ケース', r'FLUX\s*M', 'case-antec-flux-m', 'Antec FLUX M'),
    ('ケース', r'Constellation\s*C2M', 'case-antec-constellation-c2m', 'Antec Constellation C2M'),
    ('CPUクーラー', r'Skeleton\s*360', 'cooler-antec-skeleton-360-argb', 'Antec Skeleton 360 ARGB'),
    ('CPUクーラー', r'CR-?1400\s*EVO', 'cooler-jonsbo-cr-1400-evo', 'JONSBO CR-1400 EVO'),
    ('CPUクーラー', r'RZ620\s*Pro\s*TC', 'cooler-pccooler-rz620pro-tc', 'PCCOOLER CPS RZ620Pro TC'),
    ('CPUクーラー', r'FROZN[\s-]*A410', 'eq-cooler-frozn-a410', 'ID-COOLING FROZN A410(V2 の価格)'),   # 無印は3店で見つからないため、同じシリーズの V2 で比べる(2026-12-25)
]
# 型番の書いていない部品(相当品)。キー → (種類, 名前, 条件, 価格データの候補の製品ID)
EQUIV = {
    'eq-mb-b850-atx-wifi7': ('マザーボード', 'B850 ATX(Wi-Fi 7)', 'AMD B850 チップセット・ATX・Wi-Fi 7 と Bluetooth・2.5GbE 付きのマザーボードで一番安いもの',
                             ['mb-asus-tuf-gaming-b850-plus-wifi']),
    'eq-mb-b860-atx-wifi': ('マザーボード', 'B860 ATX(Wi-Fi)', 'Intel B860 チップセット・ATX・Wi-Fi 6E 以上と Bluetooth 付きのマザーボードで一番安いもの',
                            ['mb-msi-b860-gaming-plus-wifi']),
    'eq-psu-600w-platinum': ('電源', '600W 80PLUS PLATINUM', '600W 以上・80PLUS PLATINUM・ATX の電源で一番安いもの(ATX3.x・12V-2x6 対応が望ましい)', []),
    'eq-psu-750w-platinum': ('電源', '750W 80PLUS PLATINUM', '750W 以上・80PLUS PLATINUM・ATX の電源で一番安いもの(ATX3.x・12V-2x6 対応が望ましい)', []),
    'eq-psu-850w-platinum': ('電源', '850W 80PLUS PLATINUM', '850W 以上・80PLUS PLATINUM・ATX の電源で一番安いもの(ATX3.x・12V-2x6 対応が望ましい)', []),
    'eq-psu-1000w-platinum': ('電源', '1000W 80PLUS PLATINUM', '1000W 以上・80PLUS PLATINUM・ATX の電源で一番安いもの(ATX3.x・12V-2x6 対応)',
                              ['psu-msi-pro-a1000pl']),
    'eq-psu-750w-bronze': ('電源', '750W 80PLUS BRONZE', '750W 以上・80PLUS BRONZE 以上・ATX の電源で一番安いもの', []),
    'eq-psu-750w-gold': ('電源', '750W 80PLUS GOLD', '750W 以上・80PLUS GOLD・ATX3.x・12V-2x6 対応の電源で一番安いもの', []),
    'eq-cooler-air-basic': ('CPUクーラー', '120mm シングルタワー空冷', 'ファン1基・ヒートパイプ4本程度のサイドフロー空冷(価格データの候補の最安)', None),
}
# 決まった価格で比べる部品(運営者の決め)
FIXED = {
    'fixed-case-bto-only': ('ケース', 'BTO専用ケース(一律 7,000円)', 7000,
                            'BTO専用のケースは単体で買えないため、一律 7,000円で計算する(運営者の決め、2026-12-19)'),
    'fixed-case-not-sold': ('ケース', '3店で売っていないケース(一律 7,000円)', 7000,
                            'アーク・ドスパラ・パソコン工房で単体の取り扱いがないケース(GAMDIAS AURA GC8・MARS E2)は、BTO専用ケースと同じ一律 7,000円で計算する(運営者の決め、2026-12-19)'),
}
# 電源の 80PLUS のグレードの順(型番のない電源は「ワット数・グレードが同じかそれ以上」の製品の最安)
PSU_GRADES = ['STANDARD', 'BRONZE', 'SILVER', 'GOLD', 'PLATINUM', 'TITANIUM']
# FRONTIER の空冷CPUクーラー(運営者の確認、2026-12-19):CPUごとに、比べるときのクーラーと、標準構成からの追加料金
# 5700X の機種は標準のクーラー(型番の記載なし)を RT400-BK(+3,300円)に、9800X3D・7800X3D の機種は RZ620Pro TC BK(+7,700円)に変えて比べる。
# 9700X の機種は標準で RT400-BK。水冷の機種は変えない
FRONTIER_COOLER = [
    (r'5700X', 'CPS RT400-BK(空冷)', 3300),
    (r'9700X', 'CPS RT400-BK(空冷)', 0),
    (r'9800X3D|7800X3D', 'CPS RZ620Pro TC BK(空冷)', 7700),
]
# BTO本体の送料(本土・1台、税込。2026-12-19 確認)。比べるBTOの価格に足す。0 は送料無料
# FRONTIER 3,300円(商品ページ)、ツクモ G-GEAR 2,200円(ツクモの送料のご案内)、アプライド・アークは送料無料(商品ページの表示)
SHIPPING = {'FRONTIER': 3300, 'ツクモ': 2200, 'アプライド': 0, 'アーク': 0}
OS_SLOT = ('os-windows-11-home', 'Windows 11 Home', 'Windows 11 Home 日本語版。DSP版(パーツと同時購入)かパッケージ版の安い方')


def chip_of(t):
    m = CHIP_RE.search(t)
    if not m:
        return None
    c = re.sub(r'\s+', '', m.group(1)).upper().replace('TI', ' Ti').replace('XT', ' XT').replace('GRE', ' GRE')
    return re.sub(r'^(RTX|RX)', r'\1 ', c).replace('  ', ' ')


def classify(cat, text, prods):
    """部品の種類と書き方から (枠のキー, 枠の中身) を返す。決められないときは (None, 理由)"""
    t = tidy(text)
    names = {p['name']: p['id'] for p in prods.values()}
    for c, rx, pid, nm in EXACT:
        if c == cat and re.search(rx, t, re.I):
            return pid, dict(category=cat, label=nm, kind='exact', condition='', ids=[pid])
    if cat == 'CPU':
        m = CPU_RE.search(t)
        if m:
            nm = re.sub(r'\s+', ' ', m.group(1))
            pid = names.get(nm) or next((v for k, v in names.items() if k.lower() == nm.lower()), None)
            if pid:
                return pid, dict(category=cat, label=nm, kind='exact', condition='', ids=[pid])
        return None, 'CPUの型番が価格データにない'
    if cat == 'GPU':
        chip = chip_of(t)
        if not chip:
            return None, 'GPUのチップが分からない'
        vram = (re.search(r'(\d+)\s*GB', t) or [None, ''])[1]
        cap = vram + 'GB' if vram and chip in TWO_SIZES else ''
        key = 'gpu-' + slug(chip) + ('-' + cap.lower() if cap else '')
        return key, dict(category=cat, label=chip + (' ' + vram + 'GB' if vram else ''), kind='equivalent',
                         condition=f'{chip}{" " + cap if cap else ""} のカードで一番安いもの(メーカー・型番は問わない)',
                         rule={'category': 'GPU', 'group': chip, 'capacity': cap})
    if cat == 'メモリ':
        gen = 'DDR4' if re.search(r'DDR4', t, re.I) else 'DDR5' if re.search(r'DDR5', t, re.I) else None
        gb = re.search(r'(\d+)\s*GB\s*\(\s*(\d+)\s*GB\s*[×x]\s*(\d+)\s*\)', t)
        if not gen or not gb:
            return None, 'メモリの規格・容量が分からない'
        cap = gb.group(1) + 'GB'
        return f'mem-{gen.lower()}-{cap.lower()}', dict(category=cat, label=f'{gen} {cap}({gb.group(2)}GB×{gb.group(3)})', kind='equivalent',
                                                        condition=f'{gen} {cap}で一番安いもの(1枚・2枚組、速度は問わない)' if gb.group(3) == '1' else f'{gen} {cap}(2枚組)で一番安いもの(速度は問わない)',
                                                        rule={'category': 'メモリ', 'group': gen, 'capacity': cap})
    if cat == 'SSD':
        m = re.search(r'(\d+)\s*(TB|GB)', t, re.I)
        if not m:
            return None, 'SSDの容量が分からない'
        gen = 'Gen5' if re.search(r'Gen\s?5', t, re.I) else 'Gen4'
        cap = m.group(1) + m.group(2).upper()
        return f'ssd-{gen.lower()}-{cap.lower()}', dict(category=cat, label=f'M.2 NVMe {gen} {cap}', kind='equivalent',
                                                        condition=f'M.2 NVMe {gen} {cap} で一番安いもの',
                                                        rule={'category': 'SSD', 'group': gen, 'capacity': cap})
    if cat == 'CPUクーラー':
        for rx, nm in COOLER_ALIAS:
            if re.search(rx, t, re.I) and nm in names:
                return names[nm], dict(category=cat, label=nm, kind='exact', condition='', ids=[names[nm]])
        if re.search(r'記載なし|型番不明|空冷CPUクーラー\s*\(', t):
            return 'eq-cooler-air-basic', None
        return None, 'CPUクーラーの型番が価格データにない(EXACT に足す)'
    if cat == 'マザーボード':
        if re.search(r'B850', t) and re.search(r'ATX', t) and not re.search(r'MicroATX|Micro-ATX|M-ATX', t, re.I):
            return 'eq-mb-b850-atx-wifi7', None
        if re.search(r'B860', t):
            return 'eq-mb-b860-atx-wifi', None
        return None, 'マザーボードが決められない(EXACT か overrides に足す)'
    if cat == '電源':
        w = re.search(r'(\d{3,4})\s*W', t)
        g = 'platinum' if re.search(r'PLATINUM|プラチナ', t, re.I) else 'gold' if re.search(r'GOLD|ゴールド', t, re.I) else 'bronze' if re.search(r'BRONZE|ブロンズ', t, re.I) else None
        k = f'eq-psu-{w.group(1)}w-{g}' if w and g else None
        if k in EQUIV:
            return k, None
        return None, '電源が決められない(EQUIV か overrides に足す)'
    if cat == 'ケース':
        if re.search(r'GHL|66JD|G-GEAR', t):   # BTO専用のケース
            return 'fixed-case-bto-only', None
        if re.search(r'AURA\s*GC-?8|MARS\s*E2', t):   # 3店で売っていないケース
            return 'fixed-case-not-sold', None
        return None, 'ケースが決められない(EXACT か overrides に足す)'
    return None, '種類が分からない'


PART_LABELS = {'CPU': 'CPU', 'CPUクーラー': 'CPUクーラー', 'GPU': 'GPU', 'メモリ': 'メモリ', 'SSD': 'SSD',
               'マザーボード': 'マザーボード', '電源': '電源', 'ケース': 'ケース'}
SPEC_LABELS = {'CPU': 'CPU', 'クーラー': 'CPUクーラー', 'GPU': 'GPU', 'メモリ': 'メモリ', 'SSD': 'SSD',
               'マザーボード': 'マザーボード', 'マザボ': 'マザーボード', '電源': '電源', 'ケース': 'ケース'}


def bto_parts(preset):
    """構成データから、部品の種類ごとに「BTOの書き方」を取り出す(販売ページの記録と構成表の両方)"""
    vh = preset.get('verifiedHardware') or {}
    parts = {}
    for k, v in (vh.get('parts') or {}).items():
        if k in PART_LABELS and v:
            parts[PART_LABELS[k]] = [tidy(v)]
    for s in preset['state'].get('specs', []):
        c = SPEC_LABELS.get(s.get('label'))
        if c and s.get('name'):
            parts.setdefault(c, []).append(tidy(s['name']))
    return parts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--missing', action='store_true', help='調査リストを、いまの価格がない部品だけにする')
    a = ap.parse_args()
    cfg = load(ROOT / 'config.json')
    prods, obs = price_sets()
    now = now_prices(obs)
    overrides = load(OVERRIDES) if OVERRIDES.exists() else {}
    slots, btos, problems = {}, [], []

    def add_slot(key, body):
        if key not in slots:
            if body is None:
                if key in EQUIV:
                    c, nm, cond, ids = EQUIV[key]
                    if ids is None:   # 価格データの候補から選ぶ
                        names = {p['name']: p['id'] for p in prods.values()}
                        ids = [names[n] for n in AIR_BASIC if n in names]
                    body = dict(category=c, label=nm, kind='equivalent', condition=cond, ids=[key] + list(ids))
                elif key in FIXED:
                    c, nm, price, note = FIXED[key]
                    body = dict(category=c, label=nm, kind='fixed', condition=note, ids=[], fixed=price)
                elif key == OS_SLOT[0]:
                    body = dict(category='OS', label=OS_SLOT[1], kind='exact', condition=OS_SLOT[2], ids=[key])
                else:
                    raise SystemExit(f'枠 {key} の中身が分からない')
            slots[key] = dict(key=key, usedBy=[], **body)
        return slots[key]

    for b in cfg['products']:
        preset = load(ROOT / b['preset'])
        texts = bto_parts(preset)
        parts = []
        for cat in ORDER:
            if cat == 'OS':
                key, body = OS_SLOT[0], None
                written = 'Windows 11 Home(どのBTOにも付属)'
            else:
                cand = texts.get(cat) or []
                if not cand:
                    problems.append(f'{b["id"]}: {cat} の記載がない')
                    continue
                written = cand[0]
                key, body = None, None
                ov = (overrides.get(b['id']) or {}).get(cat)
                if ov:
                    key = ov
                else:
                    why = None
                    for t in cand:
                        key, body = classify(cat, t, prods)
                        if key:
                            break
                        why = body
                        body = None
                    if not key:
                        problems.append(f'{b["id"]}: {cat}「{written}」→ {why}')
                        continue
            s = add_slot(key, body)
            if b['id'] not in s['usedBy']:
                s['usedBy'].append(b['id'])
            parts.append({'category': cat, 'written': written, 'slot': key})
        options = []
        if b.get('shop') == 'FRONTIER':
            cpu = next((p['written'] for p in parts if p['category'] == 'CPU'), '')
            cool = next((p for p in parts if p['category'] == 'CPUクーラー'), None)
            rule = next((r for r in FRONTIER_COOLER if re.search(r[0], cpu)), None)
            if rule and cool and not re.search(r'水冷|AIO|DA360|360|240', cool['written']):
                key, body = classify('CPUクーラー', rule[1], prods)
                if key:
                    s = add_slot(key, body)
                    if b['id'] not in s['usedBy']:
                        s['usedBy'].append(b['id'])
                    old = slots.get(cool['slot'])
                    if old and cool['slot'] != key and b['id'] in old['usedBy']:
                        old['usedBy'].remove(b['id'])
                    if rule[2]:
                        options.append({'label': f'CPUクーラーを {rule[1].split("(")[0]} に変更', 'price': rule[2]})
                        cool['written'] = f'{rule[1].split("(")[0]}(オプション +{rule[2]:,}円。標準は「{cool["written"]}」)'
                    cool['slot'] = key
        ship = b['shipping'] if 'shipping' in b else SHIPPING.get(b.get('shop'))  # 商品ごとの送料があれば優先(ツクモの送料無料の機種など)
        if ship:
            options.append({'label': '送料', 'price': ship, 'kind': 'shipping'})
        btos.append({k: b.get(k) for k in ('id', 'tier', 'name', 'shop', 'model', 'grade', 'price', 'priceDate', 'url', 'priceNote', 'saleNote')}
                    | {'parts': parts, 'options': options})

    slots = {k: v for k, v in slots.items() if v['usedBy']}
    # 候補の製品(ルールで選ぶものは、価格データから当てはまる製品を全部)
    for s in slots.values():
        if 'rule' in s:
            r = s['rule']
            s['ids'] = sorted(p['id'] for p in prods.values()
                              if p['category'] == r['category'] and p.get('group') == r['group']
                              and (not r['capacity'] or p.get('capacity') == r['capacity']))
        m = re.fullmatch(r'eq-psu-(\d+)w-([a-z]+)', s['key'])
        if m:   # 型番のない電源:ワット数・グレードが同じかそれ以上の電源の最安(運営者の決め、2026-12-19)
            w, g = int(m.group(1)), PSU_GRADES.index(m.group(2).upper())
            def ok(p):
                pw = re.search(r'(\d+)\s*W', p.get('capacity') or '')
                pg = next((i for i, x in enumerate(PSU_GRADES) if x in (p.get('group') or '').upper()), -1)
                return p['category'] == '電源' and pw and int(pw.group(1)) >= w and pg >= g
            s['ids'] = [s['key']] + sorted(p['id'] for p in prods.values() if p['id'] != s['key'] and ok(p))
            s['condition'] = f'{w}W 以上・80PLUS {m.group(2).upper()} 以上の ATX 電源で一番安いもの'
        s['priced'] = [i for i in s['ids'] if i in now]
        # 調査が要る枠:相当品は「その枠として調べた行」がまだない、指定品は価格データにその製品がない(CPU・GPU・メモリ・SSD はふだんの価格調査)
        if 'rule' in s or s['kind'] == 'fixed':
            s['needsResearch'] = False
        elif s['key'].startswith('eq-psu-'):
            s['needsResearch'] = not s['priced']
        elif s['key'].startswith('eq-'):
            # 価格データの候補だけで決める相当品(型番の書いていない空冷)は調べない
            s['needsResearch'] = s['key'] not in prods and EQUIV.get(s['key'], (0, 0, 0, []))[3] is not None
        else:
            s['needsResearch'] = not any(i in prods for i in s['ids'])
    js = {'schema': 1, 'generated': date.today().isoformat(), 'source': 'config.json',
          'order': ORDER, 'slots': dict(sorted(slots.items(), key=lambda kv: (ORDER.index(kv[1]['category']), kv[0]))),
          'btos': btos}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(js, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')

    # 調査リスト:価格データに候補がない部品(--missing:いまの価格がない部品も)
    urls = {}
    for o in obs:
        if o.get('url'):
            urls.setdefault(o['id'], {})[o['store']] = o['url']
    rows = []
    for s in js['slots'].values():
        if s['kind'] == 'equivalent' and 'rule' in s:   # CPU・GPU・メモリ・SSD はふだんの価格調査で集める
            if not (a.missing and not s['priced']):
                continue
        elif not (s['needsResearch'] or (a.missing and not s['priced'])):
            continue
        pid = s['key']
        u = urls.get(pid, {})
        rows.append({'製品ID': pid, 'カテゴリ': s['category'], '製品名': s['label'] if s['kind'] == 'exact' else '',
                     '条件': s['condition'] or '型番どおりの製品', '種類': '指定品' if s['kind'] == 'exact' else '相当品',
                     '使うBTOの数': len(s['usedBy']),
                     'アークURL': u.get('アーク', ''), 'ドスパラURL': u.get('ドスパラ', ''), 'パソコン工房URL': u.get('パソコン工房', '')})
    with open(RESEARCH, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['製品ID', 'カテゴリ', '製品名', '条件', '種類', '使うBTOの数', 'アークURL', 'ドスパラURL', 'パソコン工房URL'])
        w.writeheader()
        w.writerows(rows)

    n_priced = sum(1 for s in slots.values() if s['priced'])
    print(f'BTO {len(btos)} 台・部品の枠 {len(slots)}(いまの価格あり {n_priced})→ {OUT.relative_to(ROOT)}')
    print(f'調査リスト {len(rows)} 件 → {RESEARCH.relative_to(ROOT)}')
    for p in problems:
        print('  要確認:', p)
    if problems:
        sys.exit(1)


if __name__ == '__main__':
    main()
