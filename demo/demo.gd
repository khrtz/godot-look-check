## Demo scene for look-check: a small PBR set (ground, rocks, metal and non-metal spheres, a
## dropped ball and a spinning ring) under a day or a dusk light.
##
## Textures and skies are CC0 Poly Haven files fetched by scripts/fetch_assets.py into
## demo/assets/ (that folder has a .gdignore; the files are read with Image.load_from_file, so no
## import step is needed and the editor never re-imports them between captures).
##
## look-check calls look_check_apply(params) before stepping the frames:
##   time   "day" (default) | "dusk"
##   break  "" | "overexposed" | "underexposed" | "warm_cast" | "blurry" | "moved_rock"
##          (deliberately broken variants for the README: the judge must reject them)
extends Node3D

const ASSETS := "res://demo/assets/"
const DAY_SKY := "kloofendal_48d_partly_cloudy_puresky_1k.hdr"
const DUSK_SKY := "venice_sunset_1k.hdr"

# Light set-ups, tuned with look-check itself (--set overrides on exposure and fog density, then
# measured) so the wide shots sit inside the luma targets of demo/look_check.toml
# (day 0.38-0.50, dusk 0.30-0.42). First version: exposure 1.0 / 1.35, fog 0.012 -> day luma 0.530,
# dusk 0.603, contrast.rms 0.080 (hazy). Now: day 0.469, dusk 0.406.
const DAY := {"sky": DAY_SKY, "sky_energy": 1.0, "exposure": 0.75, "fog": 0.004, "sun_color": Color(1.0, 0.95, 0.88),
	"sun_energy": 2.6, "sun_pitch": -42.0, "sun_yaw": -35.0, "sky_rotation": 0.0}
const DUSK := {"sky": DUSK_SKY, "sky_energy": 1.0, "exposure": 0.5, "fog": 0.004, "sun_color": Color(1.0, 0.62, 0.38),
	"sun_energy": 1.6, "sun_pitch": -9.0, "sun_yaw": 150.0, "sky_rotation": 180.0}

var env: Environment
var sky_mat: PanoramaSkyMaterial
var sun: DirectionalLight3D
var ring: MeshInstance3D
var rocks: Array[MeshInstance3D] = []
var tex_cache := {}


func _ready() -> void:
	_build_environment()
	_build_ground()
	_build_rocks()
	_build_spheres()
	_build_dynamic()
	_build_cameras()
	var params: Dictionary = get_meta("look_check_params", {})
	look_check_apply(params)


func _process(delta: float) -> void:
	ring.rotate_y(delta * 0.9)


## Idempotent: _ready applies the parameters already set as metadata, and look-check calls it again.
func look_check_apply(params: Dictionary) -> void:
	var setup: Dictionary = DUSK if String(params.get("time", "day")) == "dusk" else DAY
	sky_mat.panorama = _tex(setup["sky"], false)
	env.background_energy_multiplier = setup["sky_energy"]
	env.sky_rotation = Vector3(0.0, deg_to_rad(setup["sky_rotation"]), 0.0)
	env.tonemap_exposure = setup["exposure"]
	env.fog_density = setup["fog"]
	sun.light_color = setup["sun_color"]
	sun.light_energy = setup["sun_energy"]
	sun.rotation_degrees = Vector3(setup["sun_pitch"], setup["sun_yaw"], 0.0)
	match String(params.get("break", "")):
		"overexposed":
			env.tonemap_exposure *= 2.6
		"underexposed":
			env.tonemap_exposure *= 0.4
		"warm_cast":
			sun.light_color = Color(1.0, 0.55, 0.25)
			env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
			env.ambient_light_color = Color(0.9, 0.55, 0.3)
		"blurry":
			get_viewport().scaling_3d_mode = Viewport.SCALING_3D_MODE_BILINEAR
			get_viewport().scaling_3d_scale = 0.3
		"moved_rock":
			rocks[0].position = Vector3(-2.6, rocks[0].position.y, -0.6)
			rocks[0].rotation.y = 2.0


func _tex(file: String, normal: bool) -> Texture2D:
	var key := file + str(normal)
	if tex_cache.has(key):
		return tex_cache[key]
	var img := Image.load_from_file(ProjectSettings.globalize_path(ASSETS + file))
	if img == null:
		push_error("demo: missing %s (run python scripts/fetch_assets.py)" % file)
		img = Image.create(4, 4, false, Image.FORMAT_RGB8)
		img.fill(Color(0.5, 0.5, 1.0) if normal else Color(0.5, 0.5, 0.5))
	if not file.ends_with(".hdr"):
		img.generate_mipmaps()
	var t := ImageTexture.create_from_image(img)
	tex_cache[key] = t
	return t


func _pbr(base: String, scale: float, triplanar: bool) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_texture = _tex(base + "_diff_1k.jpg", false)
	m.normal_enabled = true
	m.normal_texture = _tex(base + "_nor_gl_1k.jpg", true)
	var arm := _tex(base + "_arm_1k.jpg", false)
	m.ao_enabled = true
	m.ao_texture = arm
	m.ao_texture_channel = BaseMaterial3D.TEXTURE_CHANNEL_RED
	m.roughness_texture = arm
	m.roughness_texture_channel = BaseMaterial3D.TEXTURE_CHANNEL_GREEN
	m.roughness = 1.0
	m.metallic_texture = arm
	m.metallic_texture_channel = BaseMaterial3D.TEXTURE_CHANNEL_BLUE
	m.metallic = 1.0
	m.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
	if triplanar:
		m.uv1_triplanar = true
		m.uv1_world_triplanar = true
		m.uv1_scale = Vector3.ONE * scale
	else:
		m.uv1_scale = Vector3(scale, scale, 1.0)
	return m


func _build_environment() -> void:
	sky_mat = PanoramaSkyMaterial.new()
	var sky := Sky.new()
	sky.sky_material = sky_mat
	sky.radiance_size = Sky.RADIANCE_SIZE_256
	env = Environment.new()
	env.background_mode = Environment.BG_SKY
	env.sky = sky
	env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	env.reflected_light_source = Environment.REFLECTION_SOURCE_SKY
	env.tonemap_mode = Environment.TONE_MAPPER_AGX
	env.ssao_enabled = true
	env.ssao_radius = 1.2
	env.ssao_intensity = 1.6
	env.ssil_enabled = false
	env.glow_enabled = false
	# aerial perspective: the far ground fades into the sky colour instead of ending at an edge
	env.fog_enabled = true
	env.fog_mode = Environment.FOG_MODE_EXPONENTIAL
	env.fog_aerial_perspective = 0.85
	env.fog_sky_affect = 0.0
	var we := WorldEnvironment.new()
	we.name = "WorldEnvironment"
	we.environment = env
	add_child(we)
	sun = DirectionalLight3D.new()
	sun.name = "Sun"
	sun.shadow_enabled = true
	sun.light_angular_distance = 1.0
	sun.directional_shadow_max_distance = 60.0
	add_child(sun)


func _build_ground() -> void:
	var pm := PlaneMesh.new()
	pm.size = Vector2(240, 240)
	var g := MeshInstance3D.new()
	g.name = "Ground"
	g.mesh = pm
	g.material_override = _pbr("coast_sand_rocks_02", 240.0 / 2.5, false)
	add_child(g)
	var body := StaticBody3D.new()
	var cs := CollisionShape3D.new()
	cs.shape = WorldBoundaryShape3D.new()
	body.add_child(cs)
	add_child(body)


## A rock: an icosphere-like sphere pushed in and out along its normal by 3D noise, flattened.
func _rock_mesh(seed_value: int) -> ArrayMesh:
	var sm := SphereMesh.new()
	sm.radial_segments = 48
	sm.rings = 24
	var arrays := sm.get_mesh_arrays()
	var verts: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var noise := FastNoiseLite.new()
	noise.seed = seed_value
	noise.frequency = 1.6
	noise.fractal_octaves = 4
	for i in verts.size():
		var v := verts[i]
		var d := 1.0 + 0.32 * noise.get_noise_3dv(v * 1.0)
		verts[i] = Vector3(v.x * d, v.y * d * 0.62, v.z * d)
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var idx: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
	var uvs: PackedVector2Array = arrays[Mesh.ARRAY_TEX_UV]
	for i in idx:
		st.set_uv(uvs[i])
		st.add_vertex(verts[i])
	st.generate_normals()
	st.generate_tangents()
	return st.commit()


func _build_rocks() -> void:
	var mat := _pbr("rock_face_03", 0.9, true)
	var spots := [[-4.2, -1.5, 1.5, 11], [3.8, -2.4, 1.9, 23], [-1.8, -4.8, 1.1, 37],
		[5.8, 1.2, 0.8, 41], [-6.4, 1.6, 0.9, 53]]
	for s in spots:
		var r := MeshInstance3D.new()
		r.name = "Rock%d" % rocks.size()
		r.mesh = _rock_mesh(s[3])
		r.material_override = mat
		r.position = Vector3(s[0], s[2] * 0.25, s[1])
		r.scale = Vector3.ONE * s[2]
		r.rotation.y = float(s[3]) * 0.7
		add_child(r)
		rocks.append(r)


func _sphere(pos: Vector3, radius: float, albedo: Color, metallic: float, roughness: float, name_: String) -> void:
	var sm := SphereMesh.new()
	sm.radius = radius
	sm.height = radius * 2.0
	sm.radial_segments = 64
	sm.rings = 32
	var m := StandardMaterial3D.new()
	m.albedo_color = albedo
	m.metallic = metallic
	m.roughness = roughness
	var mi := MeshInstance3D.new()
	mi.name = name_
	mi.mesh = sm
	mi.material_override = m
	mi.position = pos + Vector3(0, radius, 0)
	add_child(mi)


func _build_spheres() -> void:
	# metals (albedo = specular colour, metallic 1) and dielectrics, rough to smooth
	_sphere(Vector3(-2.4, 0, 0.4), 0.45, Color(1.0, 0.77, 0.34), 1.0, 0.22, "Gold")
	_sphere(Vector3(-1.2, 0, 0.6), 0.45, Color(0.56, 0.57, 0.58), 1.0, 0.5, "Steel")
	_sphere(Vector3(0.0, 0, 0.7), 0.45, Color(0.95, 0.64, 0.54), 1.0, 0.08, "Copper")
	_sphere(Vector3(1.2, 0, 0.6), 0.45, Color(0.55, 0.06, 0.04), 0.0, 0.35, "RedPlastic")
	_sphere(Vector3(2.4, 0, 0.4), 0.45, Color(0.8, 0.8, 0.78), 0.0, 0.15, "Ceramic")
	_sphere(Vector3(0.6, 0, -1.4), 0.6, Color(0.05, 0.05, 0.05), 0.0, 0.85, "Rubber")


func _build_dynamic() -> void:
	# a ball dropped at frame 0: where it rests depends on the fixed physics step
	var rb := RigidBody3D.new()
	rb.name = "DroppedBall"
	rb.position = Vector3(-0.6, 2.5, 2.0)
	rb.linear_velocity = Vector3(0.6, 0, -0.3)
	var cs := CollisionShape3D.new()
	var sh := SphereShape3D.new()
	sh.radius = 0.3
	cs.shape = sh
	rb.add_child(cs)
	var mi := MeshInstance3D.new()
	var sm := SphereMesh.new()
	sm.radius = 0.3
	sm.height = 0.6
	mi.mesh = sm
	var m := StandardMaterial3D.new()
	m.albedo_color = Color(0.15, 0.32, 0.75)
	m.roughness = 0.4
	mi.material_override = m
	rb.add_child(mi)
	add_child(rb)
	# a spinning ring: its angle depends on the frame count
	ring = MeshInstance3D.new()
	ring.name = "Ring"
	var tm := TorusMesh.new()
	tm.inner_radius = 0.75
	tm.outer_radius = 0.95
	tm.rings = 64
	tm.ring_segments = 24
	ring.mesh = tm
	var rm := StandardMaterial3D.new()
	rm.albedo_color = Color(0.91, 0.92, 0.92)
	rm.metallic = 1.0
	rm.roughness = 0.12
	ring.material_override = rm
	ring.position = Vector3(3.6, 1.15, -0.6)
	ring.rotation_degrees = Vector3(90, 0, 0)
	add_child(ring)


func _build_cameras() -> void:
	var root := Node3D.new()
	root.name = "Cameras"
	add_child(root)
	_cam(root, "Wide", Vector3(0.8, 2.3, 7.8), Vector3(0.2, 0.7, -0.8), 50.0)
	_cam(root, "Spheres", Vector3(0.3, 1.05, 3.7), Vector3(0.1, 0.45, 0.3), 40.0)
	_cam(root, "Rocks", Vector3(-7.6, 1.7, 4.4), Vector3(-3.0, 0.6, -1.6), 46.0)
	(root.get_node("Wide") as Camera3D).current = true


func _cam(parent: Node, n: String, pos: Vector3, target: Vector3, fov: float) -> void:
	var c := Camera3D.new()
	c.name = n
	c.fov = fov
	c.far = 300.0
	parent.add_child(c)
	c.position = pos
	c.look_at(target, Vector3.UP)
