## Writes a Godot Image as a NumPy .npy file (format 1.0), so the Python side reads the linear
## HDR frame with numpy.load and no EXR library.
extends RefCounted


static func save_rgbh(img: Image, path: String) -> Error:
	if img.get_format() != Image.FORMAT_RGBH:
		img = img.duplicate()
		img.convert(Image.FORMAT_RGBH)
	var w := img.get_width()
	var h := img.get_height()
	var header := "{'descr': '<f2', 'fortran_order': False, 'shape': (%d, %d, 3), }" % [h, w]
	# magic (6) + version (2) + header length (2) + header + "\n", padded to a multiple of 64
	var total := 10 + header.length() + 1
	var pad := (64 - total % 64) % 64
	header += " ".repeat(pad) + "\n"
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f == null:
		return FileAccess.get_open_error()
	f.store_buffer(PackedByteArray([0x93, 0x4E, 0x55, 0x4D, 0x50, 0x59, 1, 0]))
	f.store_16(header.length())
	f.store_buffer(header.to_ascii_buffer())
	f.store_buffer(img.get_data())
	f.close()
	return OK
