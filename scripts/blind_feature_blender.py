"""Trusted local adapter for projects using tools.build.interior_render and Blender Workbench.

Invoke with the project root and Kit request.json. Kit supplies the BSP, cameras and output
directory. No game is started. Run the adapter with the project's srctools-enabled Python.
"""
import json
import math
from pathlib import Path
import subprocess
import sys


def main(project, request):
    from srctools.bsp import BSP
    from srctools.filesys import ZipFileSystem

    request = Path(request).resolve()
    job = json.loads(request.read_text(encoding='utf-8'))
    sys.path.insert(0, str(Path(project).resolve()))
    from tools.build import interior_render as renderer

    bsp = Path(job['bsp'])
    # The exporter only needs the BSP. Its usual constructor also opens the generation VMF
    # to position design cameras; Kit has already supplied world-space cameras here.
    scene = renderer.Scene.__new__(renderer.Scene)
    scene.mapn, scene.bsp = bsp.stem, BSP(bsp)
    renderer._fs().add_sys(ZipFileSystem(str(bsp), scene.bsp.pakfile), priority=True)
    renderer.TMP = request.parent
    script = renderer.BLENDER_SCRIPT.replace('1280, 800', '960, 600')
    needle = '    p = Vector(v["pos"])'
    if needle not in script or '960, 600' not in script:
        raise RuntimeError('项目 Blender 相机脚本接口已变更')
    script = script.replace(needle, '    cam.angle = math.radians(v["fov"])\n'+needle)
    worker = request.parent/'workbench.py'
    worker.write_text(script, encoding='utf-8')
    for i, view in enumerate(job['views']):
        pose = view['pose']
        yaw, pitch = map(math.radians, (pose['yaw'], pose['pitch']))
        at = [v*renderer.U for v in pose['pos']]
        direction = (math.cos(yaw)*math.cos(pitch), math.sin(yaw)*math.cos(pitch), -math.sin(pitch))
        camera = {'pos': at, 'look': [v+d for v, d in zip(at, direction)], 'fov': pose['fov'], 'out': view['output']}
        cameras = request.parent/'camera.json'
        cameras.write_text(json.dumps([camera]), encoding='utf-8')
        # Use the exporter's local geometry extraction, including the closed door leaves,
        # decals and nearby props. All textures/meshes are freshly extracted in Kit's temp dir.
        extent = [v-1024 for v in pose['pos']] + [v+1024 for v in pose['pos']]
        obj = scene.export(extent, f'view{i}')
        subprocess.run([str(renderer.BLENDER), '-b', '--factory-startup', '--python-exit-code', '1',
                        '-P', str(worker), '--', str(obj), str(cameras)], check=True)


if __name__ == '__main__':
    main(*sys.argv[1:])
