# Physics Lab 3D (second channel, owner 2026-12-14)

3D "0% vs 100%" physics experiments (sims/lab3d.py) on their own YouTube channel, run by the same machine as
Physics Arena. `produce-lab.yml` copies the code in here (`pipeline/lab_root.sh`) and runs `pipeline/produce.py`
with `PA_CHANNEL=lab` and the secret `YT_LAB_REFRESH_TOKEN`, so queue/, videos/, results/ in this folder belong to
this channel only. 3D renders: `render3d.yml` (PA_DATA=channels/lab). New items: `python pipeline/lab3dgen.py <ids>`.
