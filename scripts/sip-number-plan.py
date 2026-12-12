#!/usr/bin/env python3
"""Generate the CPS entry list directly from the dashboard's local plan."""
from pathlib import Path
from runpy import run_path
import sys

root = Path(__file__).resolve().parents[1]
plan = run_path(str(root / "dashboard/dmr_dashboard/sip_plan.py"))["describe"]()
rows = plan["rows"]
assert [i for r in rows for i in range(r["first"], r["last"] + 1)] == list(range(plan["first"], plan["last"] + 1))
types = {"PC": "私呼", "TG": "组呼", "—": "—"}
out = [
    f"# SIP 本地号码表 v{plan['version']} · Motorola XiR E8268i",
    "",
    "在 CPS 的数字联系人中录入下表。先录前五项，再按需录入外呼预设。两台手台使用相同的联系人表，各自保留原来的无线电 ID。无需为保存联系人新建区域。",
    "",
    "**直接替换旧表。** 请同时检查旧快捷键、接收组和信道引用。16000002 和 16000003 现在分别是外呼预设 02 和 03，不能再用来挂断或振铃。不要沿用旧提示组。",
    "",
    "| 联系人名称 | DMR ID | 呼叫类型 | 用途 |",
    "| --- | ---: | --- | --- |",
]
for r in [r for r in reversed(rows) if r["key"]] + [r for r in rows if r["preset"]]:
    out.append(f"| {r['name']} | {r['first']} | {types[r['kind']]} | {r['zh']} |")
out += [
    "",
    "## CPS 2.0 中文界面",
    "",
    "- 进入「通讯录」，为每个号码单独添加「数字」条目。表中的私呼在 CPS 里叫「单呼」。路由类型保持「常规」，OVCM TX 不勾选。只有来电提示 16000095 选「组呼」。",
    "- 「电话」用于另存电话号码。本项目的手机号只在树莓派面板配置。预设 01 在手台上录为数字单呼 16000001，电话栏里的 1 与预设无关。若误加电话项，移除该项并保留数字项。",
    "- Quik-Call II 用于模拟信道的音调选呼。若要把联系人关联到物理按键，可查看控制按钮中的 One Touch Access。先保存配置副本，等隔离测试条件就绪后再验证按键。",
    "",
    "字段说明见 [MOTOTRBO CPS 2.0 帮助手册](https://www.scribd.com/document/986015976/MN006055A01-MOTOTRBO-Customer-Programming-Software-CPS-2-0) 的通讯录、数字 RX 组列表和控制按钮章节。",
    "",
    "## 接收组和信道",
    "",
    "- SIP Ring 只建一次。规划中将它加入 TS1 和 TS2 所用的数字接收组列表。若两条信道共享同一列表，只加一次。保留原组和默认发射联系人，TS1 仍为 TG91，TS2 仍为 TG46001。私呼联系人不用加入组列表。",
    "- SIP Reply 是接听后私呼回话的目标。模拟测试中首个有效应答获得通话，可以回复提示组或私呼提示源，另一台不能接管或挂断。接通后由接听者使用 SIP Hangup 或 SIP End All。单线路下两者均结束当前通话，后者也可取消待接来电。两者均保留 SIP 注册。",
    "- 在管理页「SIP 电话」填写对应预设的手机号。CPS 只写表内的八位 DMR ID。未设置的预设不触发拨号。",
    "",
    "**当前只准备联系人。** 这是本项目的本地规划，没有确认公网保留这些 ID。双时隙提示、一次 PTT 应答和转私呼只在隔离环境验证。现役网关未开启电话隔离，勿在现役话组按 PTT 测试，勿将电话组加入公网静态话组。实体手台的自动回复目标仍需验证。",
    "",
    "## 其余号段的固定用途",
    "",
    "以下均无需录入。分机号也不替代手台自己的 DMR ID。",
    "",
    "| 号码或范围 | 类型 | 用途 |",
    "| --- | --- | --- |",
]
for r in rows:
    if r["key"] or r["preset"]:
        continue
    number = str(r["first"]) if r["first"] == r["last"] else f"{r['first']}–{r['last']}"
    label = (r["name"] + " · " if r["name"] else "") + r["zh"]
    out.append(f"| {number} | {types[r['kind']]} | {label} |")
out += ["", "号码来源为 [sip_plan.py](../dashboard/dmr_dashboard/sip_plan.py)。使用 `python3 scripts/sip-number-plan.py --check` 核对清单。", ""]
target = root / "docs/sip-number-plan.md"
data = "\n".join(out).encode()
if sys.argv[1:] == ["--check"]:
    if target.read_bytes() != data:
        raise SystemExit("Number plan document out of date")
elif not sys.argv[1:]:
    target.write_bytes(data)
else:
    raise SystemExit("Usage: sip-number-plan.py [--check]")
