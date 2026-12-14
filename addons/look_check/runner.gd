## look-check capture runner.
##
## Started by the Python side (`look-check capture`) as the main scene of the user's project:
##
##   godot --path <project> --fixed-fps <fps> --disable-vsync --audio-driver Dummy \
##         res://addons/look_check/runner.tscn -- --look-check-job=<job.json>
##
## The job file names a scene, one shot (camera, parameters, property overrides) and the output
## folder. The runner instantiates the scene inside a SubViewport of the requested size, steps the
## requested number of frames (fixed delta from --fixed-fps, physics in step with it, the global
## RNG seeded), and then writes, from the same rendered frame:
##
##   <out>/<shot>.png        the tonemapped frame, 8-bit sRGB, exactly width x height
##   <out>/<shot>.exr        (hdr = true) the same frame through a linear tonemapper, half float
##   <out>/<shot>.hdr.npy    (hdr = true) the same data as a NumPy array (h, w, 3), float16
##   <out>/<shot>.meta.json  engine version, renderer, adapter, frames, timings, errors
##
## Rendering into a SubViewport makes the output size independent of the window. On Windows the
## Python side starts the window minimized and unfocusable (a temporary override.cfg); the engine
## skips drawing for a minimized window, so the runner then draws each frame itself
## (RenderingServer.force_draw) at the end of the frame, after every other node has processed.
## An off-screen window position does not work (Godot moves the window back onto a monitor) and
## --headless has no renderer.
extends Node

const LookCheckNpy := preload("res://addons/look_check/npy.gd")

var job: Dictionary = {}
var shot: Dictionary = {}
var out_base := ""
var meta := {"errors": []}
var vp: SubViewport
var vp_hdr: SubViewport
var cam: Camera3D
var cam_hdr: Camera3D
var scene: Node
var started_usec := 0
var frames_left := 0
var forced := false
signal stepped


func _ready() -> void:
	started_usec = Time.get_ticks_usec()
	process_priority = 1 << 30   # _process runs after every other node's
	set_process(false)
	var path := ""
	for a in OS.get_cmdline_user_args():
		if a.begins_with("--look-check-job="):
			path = a.substr("--look-check-job=".length())
	if path == "":
		_fail("no --look-check-job=<file> argument")
		return
	var text := FileAccess.get_file_as_string(path)
	var parsed = JSON.parse_string(text)
	if typeof(parsed) != TYPE_DICTIONARY:
		_fail("cannot read job file %s" % path)
		return
	job = parsed
	shot = job.get("shot", {})
	out_base = String(job.get("out_dir", "")).path_join(String(shot.get("name", "shot")))
	meta = {
		"shot": shot.get("name", ""),
		"scene": job.get("scene", ""),
		"engine": Engine.get_version_info(),
		"rendering_method": RenderingServer.get_current_rendering_method(),
		"rendering_driver": RenderingServer.get_current_rendering_driver_name(),
		"adapter": RenderingServer.get_video_adapter_name(),
		"adapter_vendor": RenderingServer.get_video_adapter_vendor(),
		"adapter_api": RenderingServer.get_video_adapter_api_version(),
		"os": OS.get_name(),
		"fixed_fps": Engine.get_physics_ticks_per_second(),
		"seed": int(job.get("seed", 0)),
		"errors": [],
	}
	await _run()


func _run() -> void:
	var fps := int(job.get("fps", 30))
	Engine.physics_ticks_per_second = int(job.get("physics_fps", fps))
	Engine.max_physics_steps_per_frame = 8
	meta["fixed_fps"] = fps
	meta["physics_fps"] = Engine.physics_ticks_per_second
	seed(int(job.get("seed", 0)))

	var size := Vector2i(int(job.get("width", 1280)), int(job.get("height", 720)))
	vp = _make_viewport(size, false)
	add_child(vp)

	var packed = load(String(job.get("scene", "")))
	if not (packed is PackedScene):
		_fail("cannot load scene %s" % job.get("scene", ""))
		return
	scene = packed.instantiate()
	var params: Dictionary = shot.get("params", {})
	params["seed"] = int(job.get("seed", 0))
	params["shot"] = shot.get("name", "")
	# Hooks may read the parameters before the scene builds itself (_ready).
	scene.set_meta("look_check_params", params)
	vp.add_child(scene)

	# the hooks set the scenario (time of day ...); the property overrides then adjust it
	_call_hooks(params)
	if not _apply_overrides(shot.get("set", {})):
		return
	if not _setup_camera():
		return

	if bool(job.get("hdr", false)):
		vp_hdr = _make_viewport(size, true)
		add_child(vp_hdr)
		cam_hdr = Camera3D.new()
		vp_hdr.add_child(cam_hdr)
		_sync_hdr_camera()
		cam_hdr.make_current()

	var frames := maxi(1, int(shot.get("frames", job.get("frames", 60))))
	meta["frames"] = frames
	frames_left = frames
	print("LOOK_CHECK_READY %.1fs" % (float(Time.get_ticks_usec() - started_usec) / 1e6))
	set_process(true)
	await stepped
	if not forced:
		await RenderingServer.frame_post_draw
	meta["forced_draw"] = forced
	_save()
	meta["wall_seconds"] = float(Time.get_ticks_usec() - started_usec) / 1e6
	_write_meta()
	print("LOOK_CHECK_DONE ", shot.get("name", ""))
	get_tree().quit(0 if meta["errors"].is_empty() else 1)


func _process(delta: float) -> void:
	if cam_hdr:
		_sync_hdr_camera()
	frames_left -= 1
	var done := int(meta["frames"]) - frames_left
	if done == 1 or done % 15 == 0:
		# progress for the log: a slow software renderer and a hang look the same from outside
		print("LOOK_CHECK_FRAME %d/%d %.1fs" % [done, meta["frames"], float(Time.get_ticks_usec() - started_usec) / 1e6])
	forced = DisplayServer.window_get_mode() == DisplayServer.WINDOW_MODE_MINIMIZED
	if forced:
		RenderingServer.force_draw(true, delta)
	if frames_left <= 0:
		set_process(false)
		stepped.emit()


func _make_viewport(size: Vector2i, hdr: bool) -> SubViewport:
	var v := SubViewport.new()
	v.size = size
	v.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	v.render_target_clear_mode = SubViewport.CLEAR_MODE_ALWAYS
	# A SubViewport does not take the project's quality settings the way the root window does;
	# copy the ones that change the look so the capture matches the game.
	v.msaa_3d = ProjectSettings.get_setting("rendering/anti_aliasing/quality/msaa_3d", 0)
	v.screen_space_aa = ProjectSettings.get_setting("rendering/anti_aliasing/quality/screen_space_aa", 0)
	v.use_taa = ProjectSettings.get_setting("rendering/anti_aliasing/quality/use_taa", false)
	v.use_debanding = ProjectSettings.get_setting("rendering/anti_aliasing/quality/use_debanding", false)
	v.scaling_3d_mode = ProjectSettings.get_setting("rendering/scaling_3d/mode", 0)
	v.scaling_3d_scale = ProjectSettings.get_setting("rendering/scaling_3d/scale", 1.0)
	v.mesh_lod_threshold = ProjectSettings.get_setting("rendering/mesh_lod/lod_change/threshold_pixels", 1.0)
	v.positional_shadow_atlas_size = ProjectSettings.get_setting("rendering/lights_and_shadows/positional_shadow/atlas_size", 4096)
	v.use_hdr_2d = hdr or bool(ProjectSettings.get_setting("rendering/viewport/hdr_2d", false))
	var q: Dictionary = job.get("viewport", {})
	for k in q:
		v.set(k, q[k])
	return v


## "Path/To/Node:property:sub" = value. The value is converted to the type the property has now
## (arrays become Vector2/3/4 or Color), so the config file can stay plain TOML/JSON.
func _apply_overrides(sets: Dictionary) -> bool:
	for key in sets:
		var k := String(key)
		var colon := k.find(":")
		if colon < 0:
			_fail("override %s: expected NodePath:property" % k)
			return false
		var np := k.substr(0, colon)
		var prop := k.substr(colon + 1)
		var node := scene.get_node_or_null(np) if np != "." else scene
		if node == null:
			_fail("override %s: node %s not found in the scene" % [k, np])
			return false
		var cur = node.get_indexed(prop)
		node.set_indexed(prop, _convert(sets[key], cur))
	meta["overrides"] = sets
	return true


func _convert(v, like):
	if typeof(v) == TYPE_ARRAY:
		var a: Array = v
		match typeof(like):
			TYPE_COLOR:
				return Color(a[0], a[1], a[2], a[3] if a.size() > 3 else 1.0)
			TYPE_VECTOR2:
				return Vector2(a[0], a[1])
			TYPE_VECTOR3:
				return Vector3(a[0], a[1], a[2])
			TYPE_VECTOR4:
				return Vector4(a[0], a[1], a[2], a[3])
	if typeof(like) == TYPE_INT and typeof(v) == TYPE_FLOAT:
		return int(v)
	return v


## Nodes that want the shot's parameters (time of day, weather, a deliberately broken variant ...)
## implement look_check_apply(params: Dictionary). The scene root and members of the group
## "look_check" are called, after _ready and before the first stepped frame.
func _call_hooks(params: Dictionary) -> void:
	var called := {}
	var nodes: Array = [scene]
	nodes.append_array(get_tree().get_nodes_in_group("look_check"))
	for n in nodes:
		if called.has(n) or not n.has_method("look_check_apply"):
			continue
		called[n] = true
		n.look_check_apply(params)
	meta["params"] = params


func _setup_camera() -> bool:
	var cpath := String(shot.get("camera", ""))
	if cpath != "":
		var n := scene.get_node_or_null(cpath)
		if not (n is Camera3D):
			_fail("camera %s is not a Camera3D in the scene" % cpath)
			return false
		cam = n
	else:
		cam = Camera3D.new()
		cam.name = "LookCheckCamera"
		scene.add_child(cam)
	if shot.has("position"):
		var p: Array = shot["position"]
		cam.global_position = Vector3(p[0], p[1], p[2])
	if shot.has("look_at"):
		var t: Array = shot["look_at"]
		cam.look_at(Vector3(t[0], t[1], t[2]), Vector3.UP)
	if shot.has("rotation_degrees"):
		var r: Array = shot["rotation_degrees"]
		cam.rotation_degrees = Vector3(r[0], r[1], r[2])
	if shot.has("fov"):
		cam.fov = float(shot["fov"])
	if shot.has("near"):
		cam.near = float(shot["near"])
	if shot.has("far"):
		cam.far = float(shot["far"])
	cam.make_current()
	meta["camera"] = {
		"path": cpath,
		"position": [cam.global_position.x, cam.global_position.y, cam.global_position.z],
		"basis_z": [cam.global_basis.z.x, cam.global_basis.z.y, cam.global_basis.z.z],
		"fov": cam.fov,
	}
	return true


func _sync_hdr_camera() -> void:
	cam_hdr.global_transform = cam.global_transform
	cam_hdr.projection = cam.projection
	cam_hdr.fov = cam.fov
	cam_hdr.size = cam.size
	cam_hdr.near = cam.near
	cam_hdr.far = cam.far
	cam_hdr.keep_aspect = cam.keep_aspect
	cam_hdr.h_offset = cam.h_offset
	cam_hdr.v_offset = cam.v_offset
	cam_hdr.cull_mask = cam.cull_mask
	cam_hdr.attributes = cam.attributes
	var env: Environment = cam.environment
	if env == null:
		env = vp.find_world_3d().environment
	if env != null and (cam_hdr.environment == null or cam_hdr.get_meta("src", null) != env):
		var lin: Environment = env.duplicate()
		lin.tonemap_mode = Environment.TONE_MAPPER_LINEAR
		cam_hdr.environment = lin
		cam_hdr.set_meta("src", env)


func _save() -> void:
	var img := vp.get_texture().get_image()
	if img == null:
		_fail("the viewport returned no image")
		return
	if img.get_format() != Image.FORMAT_RGB8:
		img.convert(Image.FORMAT_RGB8)
	var err := img.save_png(out_base + ".png")
	if err != OK:
		_fail("save_png failed (%d)" % err)
	meta["png"] = out_base.get_file() + ".png"
	meta["size"] = [img.get_width(), img.get_height()]
	if vp_hdr:
		var h := vp_hdr.get_texture().get_image()
		meta["hdr_source_format"] = h.get_format()
		h.convert(Image.FORMAT_RGBH)
		if h.save_exr(out_base + ".exr", false) == OK:
			meta["exr"] = out_base.get_file() + ".exr"
		if LookCheckNpy.save_rgbh(h, out_base + ".hdr.npy") == OK:
			meta["hdr_npy"] = out_base.get_file() + ".hdr.npy"


func _write_meta() -> void:
	var f := FileAccess.open(out_base + ".meta.json", FileAccess.WRITE)
	if f:
		f.store_string(JSON.stringify(meta, "  ", false))


func _fail(msg: String) -> void:
	push_error("look-check: " + msg)
	meta["errors"].append(msg)
	if out_base != "":
		_write_meta()
	print("LOOK_CHECK_FAILED ", msg)
	get_tree().quit(1)
