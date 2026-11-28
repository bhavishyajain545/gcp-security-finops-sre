"""Narrated demo of the Security + FinOps posture (python -u demo/scenes.py -> demo/demo.mp4).

Needs: Chrome started with --remote-debugging-port=9222 on a signed-in profile (console scenes are captured from it),
WSL with gcloud/terraform/bq (the drills run there), DEMO_EXTRA_PATH with ffmpeg; optional DEMO_CI_URL = a finished
run of the *posture* workflow (pick it by workflow name, not "latest").

Every drill runs BEFORE the recording (precapture) and its output is replayed over the narration, so no scene waits
on the cloud. Nothing slow happens inside a scene.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
from pathlib import Path

from recorder import Demo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROJECT = "bj-sec-finops"
REGION = "us-central1"
CDP_URL = os.environ.get("DEMO_CDP_URL", "http://127.0.0.1:9222")
CI_URL = os.environ.get("DEMO_CI_URL", "")

for p in os.environ.get("DEMO_EXTRA_PATH", "").split(os.pathsep):
    if p:
        os.environ["PATH"] = p + os.pathsep + os.environ["PATH"]
os.chdir(ROOT)


def wsl(cmd: str, timeout: int = 600) -> str:
    root = "/mnt/" + ROOT.drive[0].lower() + ROOT.as_posix()[2:]
    full = f"source ~/.gcp-env.sh; cd {root}; {cmd}"
    try:
        r = subprocess.run(["wsl", "-e", "bash", "-c", full], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "(timed out)"


def cdp_available() -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(CDP_URL + "/json/version", timeout=2):
            return True
    except Exception:
        return False


async def type_cmd(page, cmd: str, type_delay: int = 7, chunk: int = 4) -> None:
    await page.evaluate("(c) => window.__prompt(c)", "")
    for i in range(0, len(cmd), chunk):
        await page.evaluate("(c) => window.__type(c)", cmd[i:i + chunk])
        await asyncio.sleep(type_delay * chunk / 1000)


async def replay(page, steps, spread: float, type_delay: int = 5, hold: float = 2.0) -> None:
    n = max(len(steps), 1)
    pause = max(0.4, min(3.0, spread / n / 2))
    for cmd, out in steps:
        await type_cmd(page, cmd, type_delay)
        await asyncio.sleep(pause)
        await page.evaluate("(o) => window.__output(o)", out)
        await asyncio.sleep(pause)
    await asyncio.sleep(hold)


async def console_ready(tab, text: str, reload: bool = True) -> None:
    try:
        if reload:
            await tab.reload(wait_until="commit")
        await tab.wait_for_selector(f"text={text}", timeout=60000)
        await asyncio.sleep(2.5)
    except Exception as exc:
        print(f"  ! console tab not ready ({text}): {type(exc).__name__}")


NUDGE = ("() => { let d = document.getElementById('demo-nudge'); if (!d) { d = document.createElement('div'); d.id = 'demo-nudge';"
         " d.style.cssText = 'position:fixed;left:0;top:0;width:2px;height:2px;z-index:9999;background:#0b0f1a;'; document.body.appendChild(d); }"
         " d.style.background = d.style.background === 'rgb(11, 15, 26)' ? 'rgb(11, 15, 27)' : 'rgb(11, 15, 26)'; return d.style.background; }")


def trim(s: str, n: int = 2400) -> str:
    return s if len(s) <= n else s[:n] + "\n…"


def clean(s: str) -> str:
    return "\n".join(l for l in s.splitlines() if l.strip() and "WARNING" not in l and "Updated IAM policy" not in l)


NARRATION = {
    "arch": (
        "This project is a security and FinOps posture that acts, built the way an SRE would build it. Four layers. Prevent: organization policies as code, plus a custom constraint written for this "
        "organization that refuses any compute instance without a cost-center label. Detect: Cloud Asset Inventory feeds publish every IAM and resource change to Pub Sub within seconds. "
        "Respond: a Cloud Run guardian evaluates each change against a unit-tested rule set, fixes what is safe to fix on its own, alerts a human for the rest, and writes every decision to BigQuery "
        "with the detect-to-fix latency, which is the S L I of the control. Optimise: a scheduled scanner prices the waste in the project, a janitor deletes expired sandbox resources, and a budget at "
        "one hundred percent stops sandbox machines. Everything is Terraform, and a keyless read-only pipeline verifies the posture every day."
    ),
    "prevent": (
        "Prevention first, because a refused change is a finding that never existed. Three attempts. A service account key: refused, key creation is disabled by policy. A public bucket: the "
        "allUsers binding is refused by public access prevention, inherited from the organization. And a virtual machine without a cost-center label: refused by the custom constraint, with the constraint "
        "named in the error. The same machine with the label is created. Cost attribution is a precondition, not a cleanup."
    ),
    "policies": (
        "The policies as the console shows them for this project: the built-in constraints and the custom one, all enforced, all declared in Terraform. The custom constraint lives at the organization; the "
        "policy that enforces it lives on the project, so another project can opt in with one resource."
    ),
    "firewall": (
        "Now the detect and respond loop. I create a firewall rule that allows S S H from the whole internet. The asset feed sees the new rule, the guardian classifies it as an open firewall on an admin port, "
        "and disables it. The drill measures the wall clock from the create call until the rule reads disabled; the finding in BigQuery records the latency from the change itself. The rule is disabled, "
        "not deleted, so whoever created it can see what happened."
    ),
    "grant": (
        "Second drill: someone grants editor on the project to an outside Google account. The IAM policy feed publishes the new binding, the guardian recognises a sensitive role granted to a principal outside "
        "the allow list, and writes the policy back without that member. The project's own service accounts and the owner are allow-listed; a foreign service account would only raise an alert, because that "
        "might be a legitimate deployment identity, and that distinction is written in the rules, not left to whoever is on call."
    ),
    "ledger": (
        "Every decision lands in one ledger: the rule, the severity, the asset, what was done, and the seconds from change to fix. The guardian also logs every event it evaluates, including the ones that "
        "produced no finding, so a quiet log means the loop is alive, not that it is broken. The same findings drive custom metrics and a critical alert."
    ),
    "waste": (
        "FinOps with the same discipline. I plant typical waste: an unattached disk, a reserved external I P nobody uses, a stopped machine that still pays for its disk, and a running machine without an owner label. "
        "The scan prices each item in dollars per month and writes a ledger of its own. Then the same job runs as the janitor: it deletes only resources labelled sandbox whose time-to-live label has passed, "
        "and reports everything else. Deleting on heuristics is how cost tooling loses trust; deleting on an explicit contract is boring, which is the point."
    ),
    "budget": (
        "A budget on the project publishes to Pub Sub at fifty, ninety and one hundred percent, and on forecast. Billing notifies on its own schedule, so the drill publishes a message in exactly Cloud Billing's "
        "format, flagged as simulated, at one hundred and two percent. The guardian stops every running sandbox machine, and the finding says it was a simulation. The response path is the real one."
    ),
    "observe": (
        "The dashboard: violations by rule and action, detect-to-fix seconds, estimated waste by category, resources flagged. Two alerts: any critical finding, and waste above twenty dollars a month. "
        "And the pipeline: on every push and every morning, GitHub Actions unit-tests the rules and then, keylessly and read-only, verifies the live posture: policies effective, feeds present, guardian answering. "
        "If the posture drifts, the build fails."
    ),
    "wrap": (
        "Everything shown is in the repository: the policies and the custom constraint, the feeds, the guardian with its rules and tests, the scanner and janitor, the budget wiring, the ledger, metrics, "
        "alerts and dashboard, the drills with their measured seconds, and the teardown that removes it all, including the constraint from the organization. Idle, this costs about nothing. Thanks for watching."
    ),
}


async def main() -> None:
    use_cdp = cdp_available()
    demo = Demo(out_dir=HERE, cdp_url=CDP_URL if use_cdp else None, max_silence=5.0, tail=4.0)
    await demo.prepare(*NARRATION.values())
    alen = {k: (await demo._tts(v))[1] for k, v in NARRATION.items()}

    t0 = time.time()
    outs = json.loads(wsl("terraform -chdir=terraform output -json"))
    o = {k: v["value"] for k, v in outs.items()}
    print("cleanup:", wsl("drills/cleanup.sh")[-200:])

    # --- every drill runs now, sequentially; the outputs are replayed inside the scenes ---
    def run_drills() -> dict:
        d = {}
        d["prevent"] = clean(wsl("drills/preventive.sh 2>&1"))
        d["firewall"] = clean(wsl("drills/firewall.sh 2>&1"))
        d["grant"] = clean(wsl("drills/rogue-grant.sh 2>&1"))
        waste = clean(wsl("drills/waste.sh 2>&1", timeout=900))
        a, _, b = waste.partition("== scan 2")
        d["waste1"], d["waste2"] = a.strip(), ("== scan 2" + b).strip()
        d["budget"] = clean(wsl("drills/budget.sh 2>&1"))
        d["ledger"] = wsl(f"bq query --project_id={PROJECT} --use_legacy_sql=false --format=pretty "
                          f"'SELECT FORMAT_TIMESTAMP(\"%H:%M:%S\", ts) AS time, rule, severity, action, ROUND(latency_s,1) AS detect_to_fix_s, asset "
                          f"FROM `{PROJECT}.posture.findings` ORDER BY ts DESC LIMIT 9' 2>/dev/null | grep -v '^$'")
        # Cloud Run parses the guardian's JSON log lines into jsonPayload
        d["events"] = wsl(f"gcloud logging read 'resource.type=cloud_run_revision AND resource.labels.service_name=guardian AND jsonPayload.event:*' "
                          f"--project {PROJECT} --freshness=3h --limit 12 --format='table(timestamp.date(\"%H:%M:%S\"),jsonPayload.event,jsonPayload.asset,jsonPayload.content,jsonPayload.findings)' 2>/dev/null")
        d["tfcount"] = wsl("terraform -chdir=terraform state list | wc -l")
        d["tfout"] = wsl("terraform -chdir=terraform output -no-color | grep -vE 'image|table|topic|_url|number'")
        return d

    drills = await asyncio.to_thread(run_drills)
    for k, v in drills.items():
        print(f"  {k}: {len(v)} chars")
    print(f"pre-computed in {time.time() - t0:.0f}s")

    page = await demo.start()
    pol_tab = dash_tab = ci_tab = None
    if use_cdp:
        pol_tab = await demo.new_tab(f"https://console.cloud.google.com/iam-admin/orgpolicies/custom.requireCostCenterLabel?project={PROJECT}")
        dash_tab = await demo.new_tab(o["dashboard_url"])
        if CI_URL:
            ci_tab = await demo.new_tab(CI_URL)
        await demo.capture(page)

    # ---- 1 architecture (rendered BEFORE the scene; invisible repaint keeps screencast frames flowing) ----
    await page.bring_to_front()
    await page.goto((ROOT / "docs" / "architecture.html").as_uri(), wait_until="commit")
    await page.wait_for_selector(".canvas", timeout=15000)
    width = 0.0
    for _ in range(6):
        width = await page.evaluate(
            "() => { if (!document.getElementById('demo-still')) { const st = document.createElement('style'); st.id = 'demo-still'; st.textContent = '*{animation:none!important}'; document.head.appendChild(st); }"
            " document.body.style.zoom = '1.33'; document.body.style.margin = '0';"
            " return document.querySelector('.canvas').getBoundingClientRect().width; }")
        if width > 1800:
            break
        await asyncio.sleep(0.5)
    print(f"  architecture canvas width after zoom: {width:.0f}px")
    n0 = len(demo._frames)
    for _ in range(6):
        await page.evaluate(NUDGE)
        await asyncio.sleep(0.7)
        if len(demo._frames) - n0 >= 2:
            break
    print(f"  fresh frames after zoom: {len(demo._frames) - n0}")
    await asyncio.sleep(1.0)

    async def s1():
        for _ in range(int(alen["arch"] / 2) + 1):
            await asyncio.sleep(2.0)
            await page.evaluate(NUDGE)
    await demo.scene("Architecture", NARRATION["arch"], s1)

    # ---- 2 prevent ----
    await demo.terminal("Prevent: three changes the platform refuses", [])
    await asyncio.sleep(0.8)

    async def s2():
        await replay(page, [("drills/preventive.sh", drills["prevent"])], spread=alen["prevent"] * 0.4, hold=3.0)
    await demo.scene("Prevent", NARRATION["prevent"], s2, hold=1.0)

    # ---- 3 policies in the console ----
    if use_cdp:
        await console_ready(pol_tab, "requireCostCenterLabel")

        async def s3():
            await demo.capture(pol_tab)
        await demo.scene("Policies", NARRATION["policies"], s3, hold=1.5)
        await demo.capture(page)

    # ---- 4 firewall ----
    await demo.terminal("Detect → respond 1: SSH from the whole internet", [])
    await asyncio.sleep(0.8)

    async def s4():
        await replay(page, [("drills/firewall.sh", drills["firewall"])], spread=alen["firewall"] * 0.4, hold=3.0)
    await demo.scene("Open firewall", NARRATION["firewall"], s4, hold=1.0)

    # ---- 5 rogue grant ----
    await demo.terminal("Detect → respond 2: editor granted to an outsider", [])
    await asyncio.sleep(0.8)

    async def s5():
        await replay(page, [("drills/rogue-grant.sh", drills["grant"])], spread=alen["grant"] * 0.4, hold=3.0)
    await demo.scene("Rogue grant", NARRATION["grant"], s5, hold=1.0)

    # ---- 6 ledger ----
    await demo.terminal("The ledger: posture.findings + the guardian's event log", [])
    await asyncio.sleep(0.8)

    async def s6():
        await replay(page, [
            ("bq query 'SELECT time, rule, severity, action, detect_to_fix_s, asset FROM posture.findings ORDER BY ts DESC LIMIT 9'", drills["ledger"]),
            ("gcloud logging read 'service_name=guardian AND jsonPayload.event:*' --limit 12 --format=table(...)", drills["events"]),
        ], spread=alen["ledger"] * 0.5, hold=3.0)
    await demo.scene("Ledger", NARRATION["ledger"], s6, hold=1.0)

    # ---- 7 waste + janitor ----
    await demo.terminal("Optimise: plant waste → scan (priced) → janitor", [])
    await asyncio.sleep(0.8)

    async def s7():
        await replay(page, [("drills/waste.sh   # part 1: plant + scan", trim(drills["waste1"], 2000)),
                            ("# part 2: JANITOR=1", trim(drills["waste2"], 2000))], spread=alen["waste"] * 0.5, hold=3.0)
    await demo.scene("Waste and janitor", NARRATION["waste"], s7, hold=1.0)

    # ---- 8 budget ----
    await demo.terminal("Budget → action: 102% of INR 500", [])
    await asyncio.sleep(0.8)

    async def s8():
        await replay(page, [("drills/budget.sh", drills["budget"])], spread=alen["budget"] * 0.4, hold=3.0)
    await demo.scene("Budget", NARRATION["budget"], s8, hold=1.0)

    # ---- 9 dashboard + CI ----
    if use_cdp:
        await console_ready(dash_tab, "guardrail violations")
        if ci_tab is not None:
            await console_ready(ci_tab, "posture", reload=False)

        async def s9():
            await demo.capture(dash_tab)
            if ci_tab is not None:
                await asyncio.sleep(alen["observe"] * 0.55)
                await demo.capture(ci_tab)
        await demo.scene("Dashboard and CI", NARRATION["observe"], s9, hold=1.5)
        await demo.capture(page)

    # ---- 10 wrap ----
    await demo.terminal("Infrastructure as code + cleanup", [])
    await asyncio.sleep(0.8)

    async def s10():
        await replay(page, [
            ("terraform -chdir=terraform state list | wc -l", drills["tfcount"]),
            ("terraform -chdir=terraform output", drills["tfout"]),
            ("# when done: ./teardown.sh", "drill leftovers → terraform destroy (incl. the org custom constraint) → billing audit"),
        ], spread=alen["wrap"] * 0.5)
    await demo.scene("Wrap-up", NARRATION["wrap"], s10, hold=1.5)

    await demo.finish("demo")
    print("cleanup:", wsl("drills/cleanup.sh")[-200:])


if __name__ == "__main__":
    asyncio.run(main())
