"""ZH: 统一的已解析板卡/方案/配置/示例清单。版本与状态来自文件，不按目录顺序覆盖，不把模板/草案当正式支持。
EN: Unified resolved board/scheme/profile/demo manifest. Versions/status come from files, no directory-order overwrite, no template/draft promoted to supported.
"""
from __future__ import annotations
import hashlib, json
from dataclasses import dataclass, field
from pathlib import Path
from . import resources

@dataclass
class BuiltinCatalog:
    boards: dict = field(default_factory=dict)       # ZH: (board_id, revision) → 记录；EN: (board_id, revision) -> record
    schemes: dict = field(default_factory=dict)      # ZH: (scheme_id, version) → 记录；EN: (scheme_id, version) -> record
    profiles: dict = field(default_factory=dict)      # ZH: profile_id → 记录；EN: profile_id -> record
    demos: list = field(default_factory=list)
    help_ids: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    manifest: dict = field(default_factory=dict)

    def by_model(self, model, revision):
        # ZH: 身份模型+硬件修订唯一匹配。 EN: Unique match on model + hardware revision.
        return self.boards.get((None, revision)) if False else next((b for b in self.boards.values() if b.get("model")==model and b.get("revision")==revision), None)

    def board_profiles(self):
        # ZH: MainWindow 原有形状：(model, revision) -> board JSON。 EN: Legacy MainWindow shape: (model, revision) -> board JSON.
        return {(b.get("model"), b.get("revision")): b for b in self.boards.values()}

    def profile_for(self, board_id, revision, scheme_id=None):
        matches=[p for p in self.profiles.values() if p.get("board_id")==board_id and p.get("revision")==revision]
        if scheme_id is not None: matches=[p for p in matches if p.get("scheme_id")==scheme_id]
        # ZH: 显式按 profile_rev 与 id 稳定排序；不依赖文件遍历顺序。
        # EN: Stable order by profile_rev and id; no filesystem traversal order.
        return sorted(matches,key=lambda p:(p.get("profile_rev",0),p.get("id","")))[-1] if matches else None

    def validate_coverage(self, resource_root=None):
        # ZH: 检查清单每个文件存在；供候选校验/自检。 EN: Check every manifest file exists; used by candidate validation/selfcheck.
        errs=list(self.errors)
        if not self.boards: errs.append("no boards from manifest")
        if not self.schemes: errs.append("no schemes from manifest")
        if not self.profiles: errs.append("no profiles from manifest")
        return errs

    def snapshot_for_board(self, board_id, revision, scheme_id=None, profile_id=None):
        # ZH: 记录时冻结实际选中方案/配置/映射版本。 EN: Freeze the selected scheme/profile/mapping version at record time.
        b=self.boards.get((board_id,revision))
        p=self.profiles.get(profile_id) if profile_id else self.profile_for(board_id,revision,scheme_id)
        s=None
        if p is not None: s=self.schemes.get((p.get("scheme_id"),p.get("scheme_version")))
        def rh(x):
            return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()[:16] if x is not None else None
        return {"board_id":board_id,"revision":revision,"scheme_id":(p or {}).get("scheme_id"),"scheme_version":(p or {}).get("scheme_version"),
                "scheme_label":(s or {}).get("label"),"profile_id":(p or {}).get("id"),"profile_rev":(p or {}).get("profile_rev"),
                "map_id":(p or {}).get("map_id"),"wiring":(p or {}).get("wiring"),"board_digest":rh(b),"scheme_digest":rh(s),"profile_digest":rh(p),
                "status":(b or {}).get("status")}

def load_builtin() -> BuiltinCatalog:
    """ZH: 从内置清单加载所有已登记板卡、方案、配置、示例、帮助 ID。未知/缺文件如实列错误，未来新正式板须加入清单。
    EN: Load all registered boards/schemes/profiles/demos/help ids from the builtin manifest; missing entries are errors, new official boards enter via manifest."""
    cat=BuiltinCatalog(); root=resources.resource_base(); man=root/"x"; 
    try: man_doc=json.loads(resources.builtin_manifest_path().read_text(encoding="utf-8-sig"))
    except Exception as exc: cat.errors.append("manifest: "+type(exc).__name__+": "+str(exc)); return cat
    cat.manifest=man_doc
    if man_doc.get("schema")!=1: cat.errors.append("builtin manifest schema must be 1")
    for ent in man_doc.get("boards",[]):
        try:
            p=resources.boards_dir()/ent["path"]; d=json.loads(p.read_text(encoding="utf-8-sig"))
            if not isinstance(d,dict) or not d.get("board_id") or not d.get("revision"): raise ValueError("bad board")
            d=dict(d); d["_support"]=ent.get("support","unknown"); d["_source"]="builtin"; d["_path"]=ent["path"]
            cat.boards[(d["board_id"],d["revision"])]=d
        except Exception as exc: cat.errors.append("board %s: %s"%(ent.get("path"),exc))
    for name in man_doc.get("schemes",[]):
        try:
            d=json.loads((resources.schemes_dir()/name).read_text(encoding="utf-8-sig")); d=dict(d); d["_source"]="builtin"
            cat.schemes[(d["scheme_id"],d["version"])]=d
        except Exception as exc: cat.errors.append("scheme %s: %s"%(name,exc))
    for name in man_doc.get("profiles",[]):
        try:
            d=json.loads((resources.profiles_dir()/name).read_text(encoding="utf-8-sig")); d=dict(d); d["_source"]="builtin"
            cat.profiles[d["id"]]=d
        except Exception as exc: cat.errors.append("profile %s: %s"%(name,exc))
    for name in man_doc.get("demos",[]):
        if (resources.examples_dir()/name).is_file(): cat.demos.append(name)
        else: cat.errors.append("demo missing: "+name)
    cat.help_ids=list(man_doc.get("help_ids",[]))
    return cat
