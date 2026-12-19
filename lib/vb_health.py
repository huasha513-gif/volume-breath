#!/usr/bin/env python3
"""0.2.25 体检: 每回接回时程序自己比一比, 不对劲就在【呼吸·完成】前面点名, 请窗去查——别等人觉得"怎么这么胖"才发现。

查四样(阈值都在配置里, health_check=false 整个关掉):
  1. 归档连续 health_archive_fail_runs 回(缺省 2)没归成;
  2. 现役卷(不算老式卷)多于 health_active_max(缺省 = archive_full_keep + 3);
  3. (只在配置 count_thinking=true 老口径时)留下的原话里思考块占到 health_think_share(缺省 0.10)以上: 估量把它们算进去了, 重新读档时
     Claude Code 不再送它们; 0.2.27 起估量缺省不算思考块, 这一样平常不会报;
  4. 接回后头一次真请求的用量比估的多出 health_usage_over(缺省 0.10)以上, 或超过 graft_cap(这一样要等窗回了话才量得到, 另递一张)。
另: 归档时核出待办上找不到的②(卷照样归, 见 core.Run.plan_archive), 也在这里点名。
每回接回落盘时往卷册目录的 health.jsonl 追加一行(连续几回没归成靠它数)。纯函数 + 一个只追加的文件, 出错由调用方兜着, 不拦呼吸。
"""
import json
import os

FILE = "health.jsonl"
NUMS = "①②③④⑤⑥⑦⑧⑨"


def load(vol_dir, n=30):
    """最近 n 回的记录(老的在前); 没有/读不懂的行跳过."""
    rows = []
    try:
        with open(os.path.join(vol_dir, FILE), encoding="utf-8") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    rows.append(d)
    except OSError:
        pass
    return rows[-n:]


def append(vol_dir, rec):
    os.makedirs(vol_dir, exist_ok=True)
    with open(os.path.join(vol_dir, FILE), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def archive_failed(archive):
    """这一回归档是不是"该归没归成"(result["archive"] 那一项: ok=False 才算; 没超门槛、没卷可归都不算)."""
    return isinstance(archive, dict) and archive.get("ok") is False


def fail_streak(history, now_failed):
    """算上这一回, 归档已经连续几回没归成."""
    if not now_failed:
        return 0
    n = 1
    for r in reversed(history or []):
        if r.get("archive_failed"):
            n += 1
        else:
            break
    return n


def active_limit(cfg):
    v = cfg.get("health_active_max")
    if v is None:
        v = max(0, int(cfg.get("archive_full_keep") or 0)) + 3
    return int(v)


def lead_items(cfg, *, history=(), archive=None, active_normal=0, think_share=0.0, think_est=0, think_counted=True, missing=(), gap_where=""):
    """接回纸条最前面要点名的几条(一条一句, 没有不对劲的返回空表)."""
    out = []
    streak = fail_streak(list(history), archive_failed(archive))
    need = int(cfg.get("health_archive_fail_runs") or 0)
    if need and streak >= need:
        out.append(f"归档已经连续 {streak} 回没归成（这回的缘由：{str((archive or {}).get('why') or '不详')[:60]}）；"
                   "现役卷只增不减，回忆块会一回比一回胖。去 run 目录的 run.log 里看“归档”那几行，把卡住的地方解开")
    lim = active_limit(cfg)
    if lim and active_normal > lim:
        out.append(f"现役卷有 {active_normal} 卷，多过平常的上限 {lim} 卷；多半是前几回该归档的没归成，卷越攒越多")
    ts = float(cfg.get("health_think_share") or 0)
    if ts and think_counted and think_share >= ts:      # 0.2.27: 估量缺省已不算思考块, 只有 count_thinking 开着(老口径)才有虚占可报
        out.append(f"留下的原话里思考块约占 {think_share * 100:.0f}%（约 {int(think_est)} token）；估量把它们算进去了，"
                   "可重新读档以后它们多半不会再送进来，实际留在眼前的原话比估的少这么多")
    if missing:
        which = "、".join(f"卷 {m['vol']} 第 {m['k']} 件" for m in list(missing)[:8]) + ("等" if len(missing) > 8 else "")
        out.append(f"归档时核出 {len(missing)} 件没办完的在待办上找不到（{which}）；卷照样归档了，这几件记在 {gap_where}，请逐条归位")
    return out


def numbered(items):
    return "\n".join(f"{NUMS[i] if i < len(NUMS) else str(i + 1) + '.'}{t}；" for i, t in enumerate(items))


def usage_problem(real, est, cap=None, over=0.10):
    """接回后头一次真请求的用量 real 对不对劲 → 一句缘由(没问题返回空串). est = 接回前估的总量; cap = graft_cap(可无)."""
    try:
        real, est = int(real or 0), int(est or 0)
    except (TypeError, ValueError):
        return ""
    if real <= 0:
        return ""
    why = []
    if est > 0 and over and real > est * (1 + float(over)):
        why.append(f"比估的 {est} 多出 {(real - est) * 100 // est}%")
    if cap and real > int(cap):
        why.append(f"超过了接回后总量的目标上限 {int(cap)}")
    return "，".join(why)
