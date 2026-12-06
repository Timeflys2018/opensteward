"""把只读的技能导出变成可用的运行时镜像。

三件事同时成立才算对：

1. **链接可解析**——正文里指向导出其他文件的路径，改写后必须真的落到镜像里的文件；
   目标不存在的引用进 ``missing_assets``，不许留一个看起来能读的断链。
2. **复制集合最小**——技能目录整目录复制（`scripts/`、`templates/`、根级 `.md` 都在
   里面），但资源目录与连接器目录只复制**被引用**的部分：整个 `booking/` 有 1642 个
   文件，为了 18 处引用把几 MB 搬进数据根是不必要的。
3. **可增量**——内容哈希一致就不重写，第二次启动的 IO 只读不写。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

STATE_FILENAME = ".mirror-state.json"

# 路径后面可能跟的收尾标点（markdown 句子里常见）
_TRAILING = ".,;:!?)"
_PATH_CHARS = r"[^\s)\]}'\"`>]"

_SKILL_REF = re.compile(rf"/opt/muse/skills/([A-Za-z0-9_.\-]+)/({_PATH_CHARS}*)")
_ASSET_REF = re.compile(rf"/opt/muse/assets/({_PATH_CHARS}+)")
_CONNECTOR_REF = re.compile(
    rf"/opt/hatch/connectors/([A-Za-z0-9_.\-]+)(?:/({_PATH_CHARS}*))?"
)
_HATCH_BIN = re.compile(r"/opt/hatch/bin/([A-Za-z0-9_.\-]+)")
_OTHER_MUSE = re.compile(rf"/opt/muse/{_PATH_CHARS}+")


class MirrorError(RuntimeError):
    """镜像无法在允许的位置构建。"""


@dataclass
class MirroredSkill:
    dir: str
    name: str
    description: str
    include_in_prompt: bool
    body: str
    file_path: str
    missing_assets: list[str] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    required_bins: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    source_dir: str = ""


@dataclass
class MirrorResult:
    skills: list[MirroredSkill] = field(default_factory=list)
    source_error: str | None = None
    mirror_error: str | None = None


@dataclass
class _SkillPlan:
    dir: str
    source: Path
    skills_root: Path
    name: str
    description: str
    include_in_prompt: bool
    missing_assets: set[str] = field(default_factory=set)
    anchors: set[str] = field(default_factory=set)
    required_bins: set[str] = field(default_factory=set)
    notes: set[str] = field(default_factory=set)


@dataclass
class _Plans:
    skills: list[_SkillPlan] = field(default_factory=list)
    collisions: dict[str, str] = field(default_factory=dict)
    # 目标相对路径 -> (源绝对路径, 是否文本)
    files: dict[str, tuple[Path, bool]] = field(default_factory=dict)
    # 相对路径 -> 改写后的文本（仅文本文件）
    rewritten: dict[str, str] = field(default_factory=dict)


def build_mirror(
    *,
    sources: list[Path],
    mirror_root: Path,
    data_root: Path,
) -> MirrorResult:
    mirror_root = Path(mirror_root)
    data_root = Path(data_root)
    if not _is_within(mirror_root, data_root):
        raise MirrorError(f"镜像根必须落在数据根之内：{mirror_root} 不在 {data_root} 内")

    usable = [Path(s) for s in sources if Path(s).is_dir()]
    if not usable:
        detail = ", ".join(str(s) for s in sources) or "(未配置)"
        return MirrorResult(source_error=f"技能导出目录不可用：{detail}")

    plans = _plan(usable)
    _materialise(plans, mirror_root)

    skills: list[MirroredSkill] = []
    for entry in plans.skills:
        body_path = mirror_root / entry.dir / "SKILL.md"
        skills.append(
            MirroredSkill(
                dir=entry.dir,
                name=entry.name,
                description=entry.description,
                include_in_prompt=entry.include_in_prompt,
                body=body_path.read_text(encoding="utf-8"),
                file_path=str(body_path),
                missing_assets=sorted(entry.missing_assets),
                anchors=sorted(entry.anchors),
                required_bins=sorted(entry.required_bins),
                notes=sorted(entry.notes),
                source_dir=str(entry.source),
            )
        )
    return MirrorResult(skills=sorted(skills, key=lambda s: s.dir))


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


def _plan(sources: list[Path]) -> _Plans:
    plans = _Plans()
    chosen: dict[str, tuple[Path, Path]] = {}

    for skills_root in sources:
        for child in sorted(p for p in skills_root.iterdir() if p.is_dir()):
            if not (child / "SKILL.md").is_file():
                continue
            if child.name in chosen:
                # 后声明的源覆盖先声明的（与引擎"后者覆盖前者"一致），并留下可查的痕迹
                plans.collisions[child.name] = f"dir-collision:{child.name}:{skills_root}"
            chosen[child.name] = (child, skills_root)

    referenced_assets: list[tuple[Path, str]] = []
    referenced_connectors: dict[str, Path] = {}

    for dir_name, (source_dir, skills_root) in sorted(chosen.items()):
        meta = _read_skill_yaml(source_dir)
        plan = _SkillPlan(
            dir=dir_name,
            source=source_dir,
            skills_root=skills_root,
            name=str(meta.get("name") or ""),
            description=str(meta.get("description") or ""),
            include_in_prompt=meta.get("include_in_prompt") is not False,
        )
        if dir_name in plans.collisions:
            plan.notes.add(plans.collisions[dir_name])
        plans.skills.append(plan)

        for path in sorted(p for p in source_dir.rglob("*") if p.is_file()):
            rel = path.relative_to(source_dir).as_posix()
            is_text = _looks_text(path)
            plans.files[f"{dir_name}/{rel}"] = (path, is_text)
            if not is_text:
                continue
            text = _read_text(path)
            # 资源路径落在**导出根**的 skills/<rest>，不是技能自己的目录
            for match in _ASSET_REF.finditer(text):
                referenced_assets.append((skills_root, _clean(match.group(1))))
            for match in _CONNECTOR_REF.finditer(text):
                referenced_connectors.setdefault(match.group(1), skills_root.parent / "connectors")

    for skills_root, rest in referenced_assets:
        target = skills_root / rest
        if target.is_file():
            plans.files.setdefault(rest, (target, _looks_text(target)))

    for connector_id, connectors_root in sorted(referenced_connectors.items()):
        connector_dir = connectors_root / connector_id
        if not connector_dir.is_dir():
            continue
        for path in sorted(p for p in connector_dir.rglob("*") if p.is_file()):
            rel = path.relative_to(connector_dir).as_posix()
            plans.files.setdefault(
                f"connectors/{connector_id}/{rel}", (path, _looks_text(path))
            )

    for rel_key, (path, is_text) in list(plans.files.items()):
        if not is_text:
            continue
        plans.rewritten[rel_key] = _rewrite(
            _read_text(path),
            plans=plans,
            skill=_owning_skill(rel_key, plans),
        )
    return plans


def _owning_skill(rel_key: str, plans: _Plans) -> _SkillPlan | None:
    head = rel_key.split("/", 1)[0]
    for skill in plans.skills:
        if skill.dir == head:
            return skill
    return None


def _export_path(raw: str, skills_root: Path) -> Path | None:
    """把正文里的 `/opt/muse/...` 还原成导出树里的真实路径。"""
    text = raw.rstrip(_TRAILING)
    if text.startswith("/opt/muse/assets/"):
        return skills_root / text[len("/opt/muse/assets/") :]
    if text.rstrip("/") in {"/opt/muse/assets", "/opt/muse/skills"}:
        return skills_root
    if text.startswith("/opt/muse/skills/"):
        return skills_root / text[len("/opt/muse/skills/") :]
    return None


def _rewrite(text: str, *, plans: _Plans, skill: _SkillPlan | None) -> str:
    def resolved_dir(raw: str) -> bool:
        """目录引用（`assets/proactivity/cards/`、`skills/` 本身）不复制也不算缺失。

        镜像只搬文件，但正文里的目录指引指向的是真实存在的目录——把它记成缺失，
        就会让一个本来能用的技能白白降级。
        """
        if skill is None:
            return False
        target = _export_path(raw, skill.skills_root)
        return target is not None and target.is_dir()

    def note(raw: str, *, anchored: str | None = None) -> None:
        if skill is None:
            return
        skill.missing_assets.add(raw)
        if anchored:
            skill.anchors.add(anchored)

    def skill_sub(match: re.Match[str]) -> str:
        raw = match.group(0).rstrip(_TRAILING)
        suffix = match.group(0)[len(raw) :]
        path, anchor = _split_anchor(raw)
        head = match.group(1)
        rest = _clean(match.group(2) or "")
        key = f"{head}/{rest}".rstrip("/")
        if key in plans.files:
            return _placeholder(key) + (f"#{anchor}" if anchor else "") + suffix
        if resolved_dir(raw):
            return match.group(0)
        note(path)
        return match.group(0)

    def asset_sub(match: re.Match[str]) -> str:
        raw = match.group(0).rstrip(_TRAILING)
        suffix = match.group(0)[len(raw) :]
        path, anchor = _split_anchor(raw)
        key = _clean(match.group(1))
        if key in plans.files:
            return _placeholder(key) + (f"#{anchor}" if anchor else "") + suffix
        if resolved_dir(raw):
            return match.group(0)
        note(path)
        return match.group(0)

    def connector_sub(match: re.Match[str]) -> str:
        raw = match.group(0).rstrip(_TRAILING)
        suffix = match.group(0)[len(raw) :]
        path, anchor = _split_anchor(raw)
        rest = _clean(match.group(2) or "")
        key = f"connectors/{match.group(1)}" + (f"/{rest}" if rest else "")
        if key in plans.files:
            return _placeholder(key) + (f"#{anchor}" if anchor else "") + suffix
        note(path)
        return match.group(0)

    def bin_sub(match: re.Match[str]) -> str:
        if skill is not None:
            skill.required_bins.add(match.group(1))
        return match.group(0)

    def other_sub(match: re.Match[str]) -> str:
        raw = match.group(0).rstrip(_TRAILING)
        # 目录引用在 asset/skill 分支里原样放过，会再次落到这里——不能重复记缺失。
        if resolved_dir(raw):
            return match.group(0)
        note(raw)
        return match.group(0)

    text = _SKILL_REF.sub(skill_sub, text)
    text = _ASSET_REF.sub(asset_sub, text)
    text = _CONNECTOR_REF.sub(connector_sub, text)
    text = _HATCH_BIN.sub(bin_sub, text)
    return _OTHER_MUSE.sub(other_sub, text)


def _split_anchor(raw: str) -> tuple[str, str | None]:
    if "#" in raw:
        path, anchor = raw.split("#", 1)
        return path, anchor
    return raw, None


def _placeholder(rel_key: str) -> str:
    return f"__MIRROR__/{rel_key}"


def _clean(raw: str) -> str:
    return raw.rstrip(_TRAILING).lstrip("/")


def _read_skill_yaml(source_dir: Path) -> dict[str, Any]:
    path = source_dir / "skill.yaml"
    if not path.is_file():
        return {}
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _looks_text(path: Path) -> bool:
    try:
        data = path.read_bytes()
    except OSError:
        return False
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _materialise(plans: _Plans, mirror_root: Path) -> None:
    mirror_root.mkdir(parents=True, exist_ok=True)
    state_path = mirror_root / STATE_FILENAME
    previous = _load_state(state_path)
    current: dict[str, str] = {}

    for rel_key, (source, is_text) in sorted(plans.files.items()):
        target = mirror_root / rel_key
        body = plans.rewritten[rel_key].replace("__MIRROR__", str(mirror_root)) if is_text else None

        digest = _digest(source, body)
        current[rel_key] = digest
        if previous.get(rel_key) == digest and target.exists():
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        if body is None:
            shutil.copyfile(source, tmp)
        else:
            tmp.write_text(body, encoding="utf-8")
        shutil.copymode(source, tmp)
        os.replace(tmp, target)

    state_path.write_text(json.dumps(current, sort_keys=True), encoding="utf-8")


def _digest(source: Path, body: str | None) -> str:
    payload = source.read_bytes() if body is None else body.encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _load_state(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}
