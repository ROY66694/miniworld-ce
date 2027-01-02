"""测试环境生物引用解析。

- 支持数字生物 id（如 3400）、数字字符串；
- 支持官方中文生物名与少量英文常用别名；
- 未知名字直接报 ``mob_unresolved``，不猜 id。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import TestEnvError


# 官方生物表（开发者脚本帮助文档·生物表数据，2023-05-09）常用项与少量英文别名。
KNOWN_MOBS: dict[str, int] = {
    # 动物
    "嘟嘟鸟": 3400, "沃沃兽": 3401, "墩墩": 3402, "角鹿": 3403,
    "狐狸": 3407, "灵狐": 3408, "企鹅": 3409, "鸵鸟": 3411,
    "冰熊": 3412, "迅猛龙": 3413, "团子": 3414, "熊猫": 3416,
    "蜜蜂": 3418, "萤火虫": 3419, "飞鸡": 3421, "战斗鸡": 3423,
    "尖叫鸡": 3424, "灯笼鱼": 3600, "鳐鱼": 3602, "螃蟹": 3621,
    "海鸥": 3622, "海马": 3623, "水母": 3626, "飞鱼": 3627,
    "鲨鱼": 3628, "魔鬼鱼": 3629, "小狐狸": 3809, "小企鹅": 3819,
    "小冰熊": 3820, "骆驼": 3822, "沙漠狼": 3828, "猴子": 3870,
    "豹子": 3872, "红薇蝶": 3885, "兰青蝶": 3886, "香粉蝶": 3887,
    "向阳蝶": 3888, "龙信蝶": 3889, "舌钟蝶": 3890,
    # 怪物
    "野人": 3101, "野萌宝": 3102, "萌眼咻咻": 3103, "野人猎手": 3105,
    "蝙蝠": 3107, "爆爆蛋": 3109, "萌眼叮叮": 3110, "萌眼咚咚": 3111,
    "萌眼当当": 3112, "稻草人": 3121, "出气外星人": 3123,
    "熔岩巨人": 3130, "硫磺弓手": 3131, "混乱弓手": 3132,
    "海盗掠夺者": 3220, "海盗猎手": 3221, "海灵守卫": 3224,
    "虚空使徒": 3501, "远古黑龙": 3502, "熔岩黑龙": 3503,
    "混乱黑龙": 3504, "年兽野生": 3505, "小恶魔野生": 3508,
    "远古巨像": 3510, "远古叮叮": 3511, "远古咚咚": 3512,
    "远古当当": 3513, "远古巨人": 3514, "毒尾蝎": 3824,
    "沙原领主": 3825, "沙灵守卫": 3826, "巨型毒尾蝎": 3829,
    "野人祭司": 3877, "羽蛇神": 3878,
    # 村民/伙伴
    "游商": 3010, "沙漠商人": 3011, "冰原商人": 3012, "卡卡": 3095,
    "妮妮": 3096, "大山": 3097, "斯科特·李": 3098, "达尔文·李": 3099,
    "恶霸屠夫": 3120, "野人伙伴": 3200, "猎手伙伴": 3201, "萌宝伙伴": 3202,
    # 英文常用别名
    "chicken": 3400, "chook": 3400, "鸡": 3400,
    "panda": 3416, "penguin": 3409, "fox": 3407,
    "bee": 3418, "bat": 3107, "creeper": 3109,
}


@dataclass(frozen=True)
class MobDef:
    id: int
    name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": int(self.id), "name": self.name}


def normalize_mob_ref(ref: Any) -> int | str:
    """规范化生物引用：数字 id 直接保留，官方/英文别名归一为小写名字。"""
    if isinstance(ref, bool):
        raise TestEnvError("invalid_param", "mob 不能是布尔值", hint="用数字生物 id（如 3400）或生物名（如 chicken/鸡/野人）")
    if isinstance(ref, int):
        if ref <= 0:
            raise TestEnvError("invalid_param", f"生物 id 必须为正整数: {ref}")
        return int(ref)
    if isinstance(ref, str):
        s = ref.strip()
        if not s:
            raise TestEnvError("invalid_param", "mob 不能为空")
        if s.lstrip("+").isdigit():
            n = int(s)
            if n <= 0:
                raise TestEnvError("invalid_param", f"生物 id 必须为正整数: {s}")
            return n
        if s in KNOWN_MOBS:
            return s if any("\u4e00" <= ch <= "\u9fff" for ch in s) or s == "鸡" else s.lower()
        low = s.lower()
        for k in KNOWN_MOBS:
            if k.lower() == low:
                return k if any("\u4e00" <= ch <= "\u9fff" for ch in k) else k.lower()
        return s
    raise TestEnvError("invalid_type", f"mob 必须是数字 id 或字符串，收到 {type(ref).__name__}")


def resolve_mob(ref: Any) -> MobDef:
    norm = normalize_mob_ref(ref)
    if isinstance(norm, int):
        return MobDef(id=norm, name=str(norm))
    if norm in KNOWN_MOBS:
        return MobDef(id=KNOWN_MOBS[norm], name=norm)
    low = norm.lower()
    for k, v in KNOWN_MOBS.items():
        if k.lower() == low:
            return MobDef(id=v, name=k)
    raise TestEnvError(
        "mob_unresolved",
        f"无法解析生物引用: {ref!r}",
        hint="直接写数字生物 id（如 3400），或使用内置生物别名（如 chicken/鸡、野人、爆爆蛋）",
        detail={"ref": ref},
    )
