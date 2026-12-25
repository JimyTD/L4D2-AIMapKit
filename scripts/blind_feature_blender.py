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
    if '1280, 800' not in renderer.BLENDER_SCRIPT or '    p = Vector(v["pos"])' not in renderer.BLENDER_SCRIPT:
        raise RuntimeError('项目 Blender 相机脚本接口已变更')
    batch_jobs = []
    for i, view in enumerate(job['views']):
        pose = view['pose']
        yaw, pitch = map(math.radians, (pose['yaw'], pose['pitch']))
        at = [v*renderer.U for v in pose['pos']]
        direction = (math.cos(yaw)*math.cos(pitch), math.sin(yaw)*math.cos(pitch), -math.sin(pitch))
        # Use the exporter's local geometry extraction, including the closed door leaves,
        # decals and nearby props. All textures/meshes are freshly extracted in Kit's temp dir.
        extent = [v-1024 for v in pose['pos']] + [v+1024 for v in pose['pos']]
        obj = scene.export(extent, f'view{i}')
        batch_jobs.append({
            'obj': str(obj),
            'pos': at,
            'look': [v+d for v, d in zip(at, direction)],
            'fov': pose['fov'],
            'out': view['output'],
        })
    if not batch_jobs:
        return
    worker_code = '''import bpy, json, math, sys
from mathutils import Vector
args = sys.argv[sys.argv.index("--") + 1:]
jobs = json.load(open(args[0], encoding="utf-8"))
for v in jobs:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=v["obj"])
    for m in bpy.data.materials:
        m.use_backface_culling = False
        if m.name.startswith("decal_"):
            m.blend_method = "CLIP"
            m.alpha_threshold = 0.3
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display_settings.display_device = "sRGB"
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    sc.view_settings.exposure = 0.0
    sc.view_settings.gamma = 1.0
    sh = sc.display.shading
    sh.light = "FLAT"
    sh.color_type = "TEXTURE"
    sh.show_cavity = True
    sh.cavity_type = "WORLD"
    sh.show_shadows = False
    sh.show_specular_highlight = False
    sc.render.resolution_x, sc.render.resolution_y = 960, 600
    sc.display.render_aa = "8"
    w = bpy.data.worlds.new("w"); sc.world = w
    cam = bpy.data.cameras.new("cam"); cam.angle = math.radians(v["fov"]); cam.clip_start = 0.05; cam.clip_end = 200
    co = bpy.data.objects.new("cam", cam); sc.collection.objects.link(co); sc.camera = co
    p = Vector(v["pos"]); t = Vector(v["look"])
    co.location = p
    co.rotation_euler = (t - p).to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = v["out"]
    bpy.ops.render.render(write_still=True)
'''
    worker = request.parent/'workbench_batch.py'
    worker.write_text(worker_code, encoding='utf-8')
    batch_json = request.parent/'batch.json'
    batch_json.write_text(json.dumps(batch_jobs), encoding='utf-8')
    subprocess.run([str(renderer.BLENDER), '-b', '--factory-startup', '--python-exit-code', '1',
                    '-P', str(worker), '--', str(batch_json)], check=True)


if __name__ == '__main__':
    main(*sys.argv[1:])
