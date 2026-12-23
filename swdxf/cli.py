"""命令行入口。

    python run.py scan   --root <图纸目录> --workdir <工作目录>
    python run.py run    --root <图纸目录> --workdir <工作目录>
    python run.py repair --root <图纸目录> --workdir <工作目录>
    python run.py verify --root <图纸目录> --workdir <工作目录> [--depth]
    python run.py all    --root <图纸目录> --workdir <工作目录>
"""

from __future__ import annotations

import argparse
import os
import sys

from . import repair, runner, vbsgen, verify
from .config import DEFAULT_SW_EXE, DEFAULT_TEMPLATE, THICKNESS_PATTERN, Config
from .scan import load_skip_list, pending, scan

# 体积比对容差：圆弧离散化本身约 0.05%，留到 0.5% 仍能抓出漏切的小孔
GEOM_TOL = 0.005


def build_config(args) -> Config:
    return Config(
        root=args.root,
        workdir=args.workdir,
        template=args.template or DEFAULT_TEMPLATE,
        sw_exe=args.sw_exe or DEFAULT_SW_EXE,
        pattern=args.pattern or THICKNESS_PATTERN,
    )


def cmd_scan(cfg: Config, args) -> int:
    jobs, unmarked, ambiguous = scan(cfg.root, cfg.pattern)
    todo = pending(jobs, set())
    print("DXF 总数（带标记）: %d" % len(jobs))
    print("待处理: %d    已完成: %d" % (len(todo), len(jobs) - len(todo)))
    if unmarked:
        print("无厚度标记（跳过）: %d" % len(unmarked))
        for p in unmarked:
            print("  " + os.path.relpath(p, cfg.root))
    if ambiguous:
        print("厚度歧义（需人工确认）: %d" % len(ambiguous))
        for p, vals in ambiguous:
            print("  %s -> %s" % (os.path.relpath(p, cfg.root), vals))

    from collections import Counter
    dist = Counter(j["thickness"] for j in jobs)
    print("厚度分布: " + "  ".join("%dmm=%d" % (t, n) for t, n in sorted(dist.items())))
    return 0


def cmd_run(cfg: Config, args) -> int:
    jobs, _, _ = scan(cfg.root, cfg.pattern)
    skip = load_skip_list(cfg.skip_file)
    todo = pending(jobs, skip)
    if args.only_dir:
        only = os.path.abspath(args.only_dir)
        todo = [j for j in todo if j["dxf"].startswith(only)]
    if args.limit:
        todo = todo[: args.limit]
    if not todo:
        print("没有待处理任务（全部已生成或被跳过）")
        return 0

    print("本次任务: %d 件" % len(todo))
    summary = runner.supervise(cfg, todo, stall_seconds=args.stall)
    print("结果: ok=%(ok)d 拉伸失败=%(extrude_failed)d 跳过=%(skipped)d 完成=%(done)s"
          % summary)

    # 只有 VBS 正常收尾还不够：拉伸失败的件不算成功，必须让上层去补齐
    missing = [j for j in todo if not os.path.exists(j["out"])]
    if missing:
        print("未生成: %d 件" % len(missing))
        for j in missing:
            print("  " + j["rel"])
    return 0 if (summary["done"] and not missing) else 1


def cmd_repair(cfg: Config, args) -> int:
    """补齐缺失件，并重建"几何不符"的件（孔没切、体积不对）。"""
    jobs, _, _ = scan(cfg.root, cfg.pattern)
    missing = [j for j in jobs if not os.path.exists(j["out"])]
    existing = [j for j in jobs if os.path.exists(j["out"])]

    bad, manual = [], []
    if existing:
        if not runner.sw_running():
            runner.start_sw(cfg)
        print("几何校验已有 %d 件（零件体积 vs DXF 理论体积）…" % len(existing))
        rows = verify.geometry_check(cfg, existing, tol=GEOM_TOL)
        verify.print_geometry(rows)
        for r in rows:
            if r["ok"]:
                continue
            if "人工确认" in r["note"]:
                manual.append(r["job"])
            else:
                bad.append(r["job"])

    if manual:
        print("-" * 62)
        print("以下为多实体/无轮廓等需要人工确认的件，不会自动重建：")
        for job in manual:
            print("  " + job["rel"])

    todo = missing + bad
    if not todo:
        print("没有缺失或几何不符的零件")
        return 0

    print("需要修复 %d 件（缺失 %d，几何不符 %d）" % (len(todo), len(missing), len(bad)))
    fix_jobs = repair.prepare(cfg, todo)
    if not fix_jobs:
        print("没有可修复的轮廓")
        return 1

    if not runner.sw_running():
        runner.start_sw(cfg)

    print("对 %d 件执行重建" % len(fix_jobs))
    vbs = vbsgen.write_fix(cfg, fix_jobs)
    print(runner.run_vbs(vbs))

    vols = verify.read_job_volumes(cfg.fix_log_path)
    done, still = 0, []
    for job in fix_jobs:
        got = vols.get(os.path.normcase(os.path.abspath(job["out"])))
        expect = job["expect_m3"]
        good = (got is not None and expect > 0
                and abs(got - expect) / expect <= GEOM_TOL
                and os.path.exists(job["out"]))
        if good:
            # 原文件先留一份 .bak 备份，新件体积校验通过后再替换
            if os.path.exists(job["final"]):
                bak = job["final"] + ".bak.SLDPRT"
                if os.path.exists(bak):
                    os.remove(bak)
                os.replace(job["final"], bak)
            os.replace(job["out"], job["final"])
            done += 1
        else:
            if os.path.exists(job["out"]):
                os.remove(job["out"])
            still.append(job["rel"])
            print("  体积校验未通过 %s：理论 %.6f m³，实际 %s（原文件保留）"
                  % (job["rel"], expect, "取不到" if got is None else "%.6f m³" % got))

    print("修复成功 %d 件，仍缺 %d 件" % (done, len(still)))
    for rel in still:
        print("  " + rel)
    return 0 if not still else 1


def cmd_verify(cfg: Config, args) -> int:
    result = verify.coverage(cfg.root, cfg.pattern)
    verify.print_coverage(result, cfg.root)
    jobs, _, _ = scan(cfg.root, cfg.pattern)
    exist = [j for j in jobs if os.path.exists(j["out"])]
    failed = bool(result["missing"])

    if getattr(args, "geometry", False) and exist:
        if not runner.sw_running():
            runner.start_sw(cfg)
        print("-" * 62)
        rows = verify.geometry_check(cfg, exist, tol=GEOM_TOL)
        verify.print_geometry(rows)
        failed = failed or any(not r["ok"] for r in rows)

    if getattr(args, "depth", False) and result["generated"]:
        if not runner.sw_running():
            runner.start_sw(cfg)
        data = verify.depth_check(cfg, jobs)
        print("-" * 62)
        print("抽样深度校验:")
        bad = 0
        for thick, info in sorted(data.items()):
            ok = abs(info["depth_m"] - info["expect_m"]) < 1e-6
            if not ok:
                bad += 1
            print("  %2dmm -> %.4f m  %s" % (thick, info["depth_m"], "OK" if ok else "不符"))
        if not data:
            print("  未取到深度数据，请确认 SolidWorks 可正常打开零件")
        failed = failed or bool(bad)

    return 1 if failed else 0


def cmd_all(cfg: Config, args) -> int:
    """建模 -> 补齐 -> 验收。

    补齐以"输出文件是否真的存在"为准，而不是以 VBS 是否跑完为准：
    拉伸失败（FeatureExtrusion 返回 Nothing）时脚本仍会正常收尾，
    这里必须能识别出来并自动进入脏轮廓重构。
    """
    cmd_run(cfg, args)
    for round_no in (1, 2):
        # cmd_repair 会自己判断"缺失 + 几何不符"，没有要修的会立刻返回 0
        failed = cmd_repair(cfg, args)
        if failed == 0:
            break
        print("第 %d 轮修复后仍有问题" % round_no)
    # repair 阶段已经逐件校验过体积，这里只做覆盖率与深度，避免重复打开 50 多个文件
    args.geometry = False
    return cmd_verify(cfg, args)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="swdxf", description="批量把 DXF 拉伸成 SolidWorks 零件")
    parser.add_argument("--root", required=True, help="DXF 所在目录（会递归扫描）")
    parser.add_argument("--workdir", required=True, help="存放脚本、日志、临时清理文件的目录")
    parser.add_argument("--template", default=None, help="零件模板 prtdot 路径")
    parser.add_argument("--sw-exe", default=None, help="SLDWORKS.exe 路径")
    parser.add_argument("--pattern", default=None, help="厚度识别正则")

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="只扫描，不建模")
    p_scan.set_defaults(func=cmd_scan)

    p_run = sub.add_parser("run", help="批量建模（带崩溃自愈）")
    p_run.add_argument("--only-dir", default=None, help="只处理指定子目录")
    p_run.add_argument("--limit", type=int, default=0, help="只处理前 N 件，用于试跑")
    p_run.add_argument("--stall", type=int, default=100, help="多少秒无日志判定为卡死")
    p_run.set_defaults(func=cmd_run)

    p_fix = sub.add_parser("repair", help="重构无法成面的轮廓并补建")
    p_fix.add_argument("--stall", type=int, default=100)
    p_fix.set_defaults(func=cmd_repair)

    p_verify = sub.add_parser("verify", help="按目录核对覆盖率")
    p_verify.add_argument("--depth", action="store_true", help="同时抽样校验拉伸深度")
    p_verify.add_argument("--geometry", action="store_true",
                          help="逐件比对零件体积与 DXF 理论体积（查孔有没有切掉）")
    p_verify.set_defaults(func=cmd_verify)

    p_all = sub.add_parser("all", help="run -> repair -> verify 一条龙")
    p_all.add_argument("--only-dir", default=None)
    p_all.add_argument("--limit", type=int, default=0)
    p_all.add_argument("--stall", type=int, default=100)
    p_all.add_argument("--depth", action="store_true")
    p_all.add_argument("--geometry", action="store_true")
    p_all.set_defaults(func=cmd_all)

    args = parser.parse_args(argv)
    cfg = build_config(args)
    return args.func(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
