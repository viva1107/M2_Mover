#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小修改：三个批量小功能。

① fix_skin_ribbons：修改 nSkinProfiles（0x44，MD21 为 chunk+0x44）以及
   全部 Ribbon 记录的 nTextures（记录内 +0x14）。输入 0/空 = 保持不动。
② fix_helm_names：识别文件名 …_helm_种族_性别，纯改名输出——
   M2 以 helm_…_种族性别 命名，对应的 .skin/.anim 一并改名复制，
   内容一字节不改。只处理 m2/skin/anim，其他格式不动，
   输出文件保留原时间戳。
③ relocate_blocks：把 Loops、Name、TextureCombiner 三个数据块后置到
   264 文件末尾。Loops 与 Name 以 274 为准——274 有就复制，没有就置 0；
   TextureCombiner 取自 264 自身。偏移字段同步更新（全部前移，
   符合 010 模板方向性）。
"""

import os
import re
import struct
import shutil
from pathlib import Path

from M2_Mover import M2Error, parse_m2

HELM_PARTS = ("helm", "helmet")  # helm 与 helmet 视为同一段
GENDER_PART = re.compile(r"^[mf]$", re.IGNORECASE)
RACE_PART = re.compile(r"^[a-z]{2}$", re.IGNORECASE)


def _base(data):
    if data[:4] == b"MD21":
        pos = data.find(b"MD20", 4)
        if pos < 0 or pos + 0x130 > len(data):
            raise M2Error("MD21 文件缺少内嵌 MD20 数据块。")
        return pos
    if data[:4] == b"MD20":
        return 0
    raise M2Error("不是有效的 M2 文件。")


# ---------------------------------------------------------------- ①

def fix_skin_ribbons(target_path, output_path,
                     skin_profiles=None, ribbon_ntex=None):
    """修改 nSkinProfiles 与 Ribbon.nTextures，另存为新文件。"""
    md20 = Path(target_path).read_bytes()
    base = _base(md20)
    data = bytearray(md20)
    changed = []

    if skin_profiles:
        struct.pack_into("<I", data, base + 0x44, skin_profiles)
        changed.append("nSkinProfiles=%d" % skin_profiles)

    if ribbon_ntex:
        n, off = struct.unpack_from("<II", data, base + 0x120)
        if n:
            if off + n * 0xB0 > len(data):
                raise M2Error("Ribbon 表超出文件末尾，无法修改。")
            for i in range(n):
                struct.pack_into("<i", data, base + off + i * 0xB0 + 0x14,
                                 ribbon_ntex)
            changed.append("Ribbon.nTextures=%d（%d 条）" % (ribbon_ntex, n))

    if not changed:
        raise M2Error("没有需要修改的项目（两个值均为 0 或未填）。")

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    try:
        temporary.write_bytes(data)
        os.replace(str(temporary), str(output))
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"changed": changed}


# ---------------------------------------------------------------- ②

def transform_helm_name(name):
    """识别 helm／种族／性别 三段（位置任意），改为 helm_其余部分_种族性别。

    例：
      cloth_raidpriestprimalist_d_01_helm_za_m → helm_cloth_raidpriestprimalist_d_01_zam
      cloth_helm_raidpriestprimalist_d_01_tr_f → helm_cloth_raidpriestprimalist_d_01_trf
    不匹配返回 None。
    """
    parts = name.split("_")
    try:
        helm_index = next(i for i, p in enumerate(parts)
                          if p.lower() in HELM_PARTS)
    except StopIteration:
        return None
    # 种族（2 字母）与性别（m/f 单字母）相邻成对，取最后一对且不与 helm 重叠
    race_index = None
    for i in range(len(parts) - 1):
        if i == helm_index or i + 1 == helm_index:
            continue
        if (RACE_PART.match(parts[i]) and GENDER_PART.match(parts[i + 1])):
            race_index = i
    if race_index is None:
        return None
    gender_index = race_index + 1
    remaining = [p for i, p in enumerate(parts)
                 if i not in (helm_index, race_index, gender_index)]
    if not remaining:
        return None
    return "helm_%s_%s%s" % ("_".join(remaining),
                             parts[race_index], parts[gender_index])


def _iter_related_files(input_path):
    """输入文件同目录下、以文件名为前缀的 .skin / .anim 文件。

    重命名只涉及 m2／skin／anim 三种格式，其他文件一律不处理。
    """
    folder = input_path.parent
    stem = input_path.stem
    results = []
    for child in sorted(folder.iterdir()):
        if (child.is_file()
                and child.suffix.lower() in (".skin", ".anim")
                and child.stem.startswith(stem)):
            results.append(child)
    return results


def fix_helm_names(input_path, output_dir):
    """处理单个 M2：文件名匹配 helm 三段则**纯改名**输出。

    只重命名 m2／skin／anim 三种文件（内容一字节不改），其他格式不动；
    输出文件保留原时间戳。返回结果字典。
    """
    old_stem = Path(input_path).stem
    new_stem = transform_helm_name(old_stem)
    if not new_stem:
        return {"status": "skipped", "reason": "未识别 helm/种族/性别 三段",
                "name": old_stem}

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out_m2 = output_dir / (new_stem + ".m2")
    shutil.copyfile(str(input_path), str(out_m2))
    shutil.copystat(str(input_path), str(out_m2))

    related = []
    for f in _iter_related_files(Path(input_path)):
        out_rel = output_dir / (new_stem + f.name[len(old_stem):])
        shutil.copyfile(str(f), str(out_rel))
        shutil.copystat(str(f), str(out_rel))
        related.append(out_rel.name)
    return {"status": "ok", "old": old_stem, "new": new_stem,
            "stem_old": old_stem, "stem_new": new_stem,
            "output": str(out_m2), "skins": related}


def strip_md21_prefix(input_path, output_dir):
    """删除 274 文件开头的 8 字节 MD21 头，并把位于 0x130 的块搬到文件末尾。

    参照 globalsequences.1sc：
      1. DeleteBytes(0, 8)；
      2. 若 Animations（0x1C/0x20，记录 0x40）／GlobalSequences（0x14/0x18，
         记录 4 字节）／Name（0x08/0x0C）的偏移 == 0x130，
         则把该块搬到文件末尾（前后各垫 4 个 0 字节），并写回新偏移。
    其余内容一字节不改；输出到指定目录，保留原时间戳。
    """
    data = Path(input_path).read_bytes()
    if data[:4] != b"MD21":
        return {"status": "skipped", "reason": "不是 MD21 文件"}
    data = data[8:]  # DeleteBytes(0, 8)
    result = bytearray(data)
    moved = []

    # (计数位置, 偏移位置, 单条大小, 名称)
    blocks = ((0x1C, 0x20, 0x40, "Animations"),
              (0x14, 0x18, 4, "GlobalSequences"),
              (0x08, 0x0C, None, "Name"))

    for count_pos, offset_pos, item_size, label in blocks:
        count, ofs = struct.unpack_from("<II", result, count_pos)
        if count == 0:
            continue
        block_size = count * item_size if item_size else count
        if ofs != 0x130:
            continue
        if ofs + block_size > len(result):
            return {"status": "error",
                    "reason": "%s 块越界（ofs=0x%X 大小 %d）" % (label, ofs, block_size)}
        payload = bytes(result[ofs:ofs + block_size])
        aligned = (len(result) + 3) & ~3
        result.extend(b"\x00" * (aligned - len(result)))
        result.extend(b"\x00" * 4)            # 前垫 4 字节
        new_ofs = len(result)
        result.extend(payload)
        result.extend(b"\x00" * 4)            # 后垫 4 字节
        struct.pack_into("<I", result, offset_pos, new_ofs)
        moved.append("%s（%d 字节 → 0x%X）" % (label, block_size, new_ofs))

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / Path(input_path).name
    temporary = out.with_name(out.name + ".tmp")
    try:
        temporary.write_bytes(bytes(result))
        os.replace(str(temporary), str(out))
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"status": "ok", "output": str(out), "size": len(result), "moved": moved}


def lock_texture_layer(input_path, output_dir):
    """把 M2 头部标志字段（0x10）的 Unk_0x10 位（0x10）置 1（锁定纹理层）。

    仅设置标志位，其余内容一字节不改；输出到指定目录，保留原时间戳。
    """
    data = Path(input_path).read_bytes()
    base = _base(data)
    flags = struct.unpack_from("<I", data, base + 0x10)[0]
    if flags & 0x10:
        return {"status": "skipped", "reason": "Unk_0x10 已是 1"}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / Path(input_path).name
    modified = bytearray(data)
    struct.pack_into("<I", modified, base + 0x10, flags | 0x10)
    temporary = out.with_name(out.name + ".tmp")
    try:
        temporary.write_bytes(modified)
        os.replace(str(temporary), str(out))
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"status": "ok", "output": str(out), "flags_before": flags,
            "flags_after": flags | 0x10}


def _valid_materials(data, base, count, ofs):
    """校验 (count, ofs) 是否为合法材质表（4 字节记录 flags+blending）。
    返回表绝对偏移或 None。"""
    if count == 0 or count > 0x400:
        return None
    size = len(data)
    for table in (base + ofs, ofs):          # chunk 相对优先，其次文件绝对
        if table < base or table + count * 4 > size:
            continue
        ok = True
        for i in range(count):
            flags, blend = struct.unpack_from("<HH", data, table + i * 4)
            if blend > 7:
                ok = False
                break
        if ok:
            return table
    return None


def _find_materials_table(data, base):
    """定位材质表：4 字节记录 (u16 flags + u16 blendingMode)。
    v264/v274 统一布局：nViews 为单字段，材质表在 chunk 0x70/0x74；
    带 ofsViews 的旧布局整体 +4（0x74/0x78）。先按布局直取，
    失败再扫描 0x5C..0xA8，取 count 最大者。返回 (count, 表绝对偏移) 或 None。"""
    for count_pos, offset_pos in ((0x70, 0x74), (0x74, 0x78)):
        count, ofs = struct.unpack_from("<II", data, base + count_pos)
        table = _valid_materials(data, base, count, ofs)
        if table is not None:
            return count, table
    best = None
    for pos in range(0x5C, 0xA8, 4):
        count, ofs = struct.unpack_from("<II", data, base + pos)
        if count < 2 or count > 0x400:
            continue
        table = _valid_materials(data, base, count, ofs)
        if table is not None and (best is None or count > best[0]):
            best = (count, table)
    return best


def fix_materials_blend(input_path, output_dir):
    """把 Materials 里 blendingmode == RM_BLENDADD(7) 的记录统一改为 RM_NO_ALPHA_ADD(3)。

    材质表记录为 4 字节：flags(u16) + blendingmode(u16, +0x02)，
    位置由 _find_materials_table 自动探测（Cata+ 0x70/0x74，旧布局后移 4 字节）。
    其余内容一字节不改。没有 7 时返回 skipped；输出到指定目录，用当前时间。
    """
    data = Path(input_path).read_bytes()
    base = _base(data)
    found = _find_materials_table(data, base)
    if found is None:
        return {"status": "error", "reason": "未找到合法的材质表"}
    count, table = found
    modified = bytearray(data)
    changed = 0
    for i in range(count):
        pos = table + i * 4 + 2
        if struct.unpack_from("<H", modified, pos)[0] == 7:
            struct.pack_into("<H", modified, pos, 3)
            changed += 1
    if not changed:
        return {"status": "skipped", "reason": "没有 RM_BLENDADD(7)"}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / Path(input_path).name
    temporary = out.with_name(out.name + ".tmp")
    try:
        temporary.write_bytes(bytes(modified))
        os.replace(str(temporary), str(out))
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"status": "ok", "output": str(out), "changed": changed, "total": count}


def fix_materials_blend_264(input_path, output_dir):
    """把 Materials 里 blendingmode == RM_NO_ALPHA_ADD(3) 的记录统一改为 RM_ALPHA(2)。

    仅处理版本 264（MD20）文件。材质表记录 4 字节：flags(u16) + blendingmode(u16, +0x02)，
    位置由 _find_materials_table 自动探测。其余内容一字节不改。
    没有 3 时返回 skipped；输出到指定目录，用当前时间。
    """
    data = Path(input_path).read_bytes()
    base = _base(data)
    version = struct.unpack_from("<I", data, base + 4)[0]
    if version != 264:
        return {"status": "error", "reason": "仅支持 264（MD20）文件"}
    found = _find_materials_table(data, base)
    if found is None:
        return {"status": "error", "reason": "未找到合法的材质表"}
    count, table = found
    modified = bytearray(data)
    changed = 0
    for i in range(count):
        pos = table + i * 4 + 2
        if struct.unpack_from("<H", modified, pos)[0] == 3:
            struct.pack_into("<H", modified, pos, 2)
            changed += 1
    if not changed:
        return {"status": "skipped", "reason": "没有 RM_NO_ALPHA_ADD(3)"}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / Path(input_path).name
    temporary = out.with_name(out.name + ".tmp")
    try:
        temporary.write_bytes(bytes(modified))
        os.replace(str(temporary), str(out))
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"status": "ok", "output": str(out), "changed": changed, "total": count}


# ---------------------------------------------------------------- ③

def relocate_blocks(high_path, low_path, output_path):
    """把 Loops/Name/TextureCombiner 三个块后置到 264 文件末尾。

    high_path：同名 274 文件（可为 None）；Loops/Name 内容取自它（如有），
    否则保留 264 自身内容。TextureCombiner 只取 264 自身。
    """
    low = Path(low_path).read_bytes()
    base = _base(low)
    if base != 0:
        raise M2Error("目标必须是 264（MD20）文件。")
    parse_m2(low)

    high = None
    high_base = 0
    if high_path and Path(high_path).exists():
        high = Path(high_path).read_bytes()
        high_base = _base(high)

    data = bytearray(low)
    appended = bytearray()
    base_len = len(data)
    moved = []

    def append_block(payload):
        aligned = (base_len + len(appended) + 3) & ~3
        appended.extend(b"\x00" * (aligned - (base_len + len(appended))))
        appended.extend(payload)
        return aligned

    # Loops（0x14/0x18）——以 274 为准：有就复制后置，没有就置 0
    loops_payload = None
    n_loops = 0
    if high is not None:
        hn, ho = struct.unpack_from("<II", high, high_base + 0x14)
        if hn and ho + hn * 4 <= len(high):
            loops_payload = high[high_base + ho:high_base + ho + hn * 4]
            n_loops = hn
    if loops_payload:
        new_ofs = append_block(loops_payload)
        struct.pack_into("<II", data, 0x14, n_loops, new_ofs)
        moved.append("Loops（%d 项，复制自 274）" % n_loops)
    else:
        struct.pack_into("<II", data, 0x14, 0, 0)
        moved.append("Loops（置 0）")

    # Name（0x08/0x0C）——以 274 为准：274 有名字就复制其内容后置；
    # 274 没有名字（或缺失配对）就把 264 的名字置 0
    name_payload = None
    name_len = 0
    if high is not None:
        hl, ho2 = struct.unpack_from("<II", high, high_base + 0x08)
        if hl and ho2 + hl <= len(high):
            name_payload = high[high_base + ho2:high_base + ho2 + hl]
            name_len = hl
    if name_payload:
        new_ofs = append_block(name_payload)
        struct.pack_into("<I", data, 0x0C, new_ofs)
        struct.pack_into("<I", data, 0x08, name_len)
        moved.append("Name（%d 字节，复制自 274）" % len(name_payload))
    else:
        struct.pack_into("<II", data, 0x08, 0, 0)
        moved.append("Name（置 0）")

    # TextureCombiner（0x130/0x134，需 flags 0x8）
    flags = struct.unpack_from("<I", low, 0x10)[0]
    if flags & 8:
        n_tc, ofs_tc = struct.unpack_from("<II", low, 0x130)
        if n_tc and ofs_tc + n_tc * 2 <= len(low):
            payload = low[ofs_tc:ofs_tc + n_tc * 2]
            new_ofs = append_block(payload)
            struct.pack_into("<I", data, 0x134, new_ofs)
            moved.append("TextureCombiner（%d 项）" % n_tc)

    if not moved:
        raise M2Error("没有可后置的数据块。")

    data.extend(appended)

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    try:
        temporary.write_bytes(data)
        os.replace(str(temporary), str(output))
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"moved": moved, "output_size": len(data)}


# ------------------ TextureCombiner 追加（264） ------------------

TC_HEADER_OFS_FIELDS = (0x0C, 0x18, 0x20, 0x28, 0x30, 0x38, 0x40, 0x4C, 0x54,
                        0x5C, 0x64, 0x6C, 0x74, 0x7C, 0x84, 0x8C, 0x94, 0x9C,
                        0xDC, 0xE4, 0xEC, 0xF4, 0xFC, 0x104, 0x10C, 0x114,
                        0x11C, 0x124, 0x12C)


def parse_texture_combiner_spec(spec):
    """'1/3,1/4' → [(1,3),(1,4)]；非法返回 None。"""
    items = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "/" not in part:
            return None
        a, b = part.split("/", 1)
        try:
            fa, fb = int(a), int(b)
        except ValueError:
            return None
        if not (0 <= fa <= 0xFFFF and 0 <= fb <= 7):
            return None
        items.append((fa, fb))
    return items


def _fix_tracks_after_insert(data, old_len):
    """0x130 处插入 8 字节后，修正记录表内 M2Track 偏移（0x130≤v<old_len 的 +8）。
    M2Track = u16+u16+u32 n+u32 ofs+u32 n+u32 ofs，ofs 在 track+4 / +12。
    v264 Bone 记录 0x58 字节（tracks @ +0x10/+0x24/+0x38，+0x0C 是浮点不动）。
    含 Events/灯/相机/ribbon/粒子则返回 False（不冒险）。"""
    # (count位, ofs位, 记录大小, [(track起始, [track内ofs偏移])])
    tables = (
        (0x2C, 0x30, 0x58, ((0x10, (8, 16)), (0x24, (8, 16)), (0x38, (8, 16)))),  # Bones
        (0x48, 0x4C, 40, ((0x00, (8, 16)), (0x14, (8, 16)))),                      # Colors
        (0x58, 0x5C, 20, ((0x00, (8, 16)),)),                                      # TexWeights
        (0x60, 0x64, 20, ((0x00, (8, 16)),)),                                      # TexTransforms
    )
    for cp, op, rsize, tracks in tables:
        n, ofs = struct.unpack_from("<II", data, cp)
        if n == 0:
            continue
        if ofs == 0 or ofs + n * rsize > len(data):
            raise M2Error("数据块越界，文件结构异常。")
        for i in range(n):
            rec = ofs + i * rsize
            for tbase, olist in tracks:
                for o in olist:
                    pos = rec + tbase + o
                    v = struct.unpack_from("<I", data, pos)[0]
                    if 0x130 <= v < old_len:
                        struct.pack_into("<I", data, pos, v + 8)
    # Textures：16 字节记录，ofsName 在 +0x0C
    n_tex, ofs_tex = struct.unpack_from("<II", data, 0x50)
    if n_tex:
        if ofs_tex == 0 or ofs_tex + n_tex * 16 > len(data):
            raise M2Error("Textures 数据块越界。")
        for i in range(n_tex):
            pos = ofs_tex + i * 16 + 0x0C
            v = struct.unpack_from("<I", data, pos)[0]
            if 0x130 <= v < old_len:
                struct.pack_into("<I", data, pos, v + 8)
    for cp in (0x100, 0x108, 0x110, 0x120, 0x128):  # Events/Lights/Cameras/Ribbon/Particles
        if struct.unpack_from("<I", data, cp)[0]:
            return False
    return True


def fix_texture_combiner(input_path, output_dir, spec):
    """TextureCombiner 追加（仅 264/MD20）：在已有表末尾追加新记录；
    无表则新建；flags 无 0x8 时插入 0x130/0x134 字段并修正全部偏移。
    n 按 u16 个数存储（1 条记录 = 2）。其余内容不改，输出用当前时间。"""
    items = parse_texture_combiner_spec(spec)
    if not items:
        return {"status": "error", "reason": "格式无效（示例 1/3 或 1/3,1/4）"}
    data = bytearray(Path(input_path).read_bytes())
    if _base(data) != 0:
        return {"status": "error", "reason": "仅支持 264（MD20）文件"}
    parse_m2(data)
    flags = struct.unpack_from("<I", data, 0x10)[0]
    payload = b"".join(struct.pack("<HH", a, b) for a, b in items)

    if flags & 8:
        n_tc, ofs_tc = struct.unpack_from("<II", data, 0x130)
        old = b""
        if n_tc:
            if ofs_tc == 0 or ofs_tc + n_tc * 2 > len(data):
                return {"status": "error", "reason": "TextureCombiner 表越界"}
            old = bytes(data[ofs_tc:ofs_tc + n_tc * 2])
    else:
        n_tc, ofs_tc = 0, 0
        old = b""
        old_len = len(data)
        data = data[:0x130] + b"\x00" * 8 + data[0x130:]
        for pos in TC_HEADER_OFS_FIELDS:
            v = struct.unpack_from("<I", data, pos)[0]
            if 0x130 <= v < old_len:
                struct.pack_into("<I", data, pos, v + 8)
        if not _fix_tracks_after_insert(data, old_len):
            return {"status": "error",
                    "reason": "含 Events/灯/相机/ribbon/粒子，自动插字段风险高，未处理"}
        struct.pack_into("<I", data, 0x10, flags | 8)

    new_ofs = (len(data) + 3) & ~3
    data.extend(b"\x00" * (new_ofs - len(data)))
    data.extend(old)
    data.extend(payload)
    struct.pack_into("<II", data, 0x130, n_tc + len(items) * 2, new_ofs)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / Path(input_path).name
    temporary = out.with_name(out.name + ".tmp")
    try:
        temporary.write_bytes(bytes(data))
        os.replace(str(temporary), str(out))
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"status": "ok", "output": str(out),
            "before_records": n_tc // 2,
            "after_records": (n_tc + len(items) * 2) // 2}
