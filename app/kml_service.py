import hashlib
import math
import os
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any
from xml.dom import minidom

KML_URI = "http://www.opengis.net/kml/2.2"
KML_NS = {"kml": KML_URI}
APP_SOURCE_TAG = "sector_kml_gui"
DEFAULT_COLOR = "3F0000FF"


@dataclass
class ProjectState:
    points: list[dict[str, Any]]
    azimuths: dict[str, int]
    forward: int
    backward: int
    side: int
    color: str


def parse_kml_state(kml_file_path: str) -> ProjectState:
    tree = ET.parse(kml_file_path)
    root = tree.getroot()
    settings = _extract_document_settings(root)
    loaded_azimuths = _extract_saved_azimuths(root)

    points: list[dict[str, Any]] = []
    for idx, placemark in enumerate(root.findall(".//kml:Placemark", KML_NS), start=1):
        point = placemark.find(".//kml:Point", KML_NS)
        if point is None:
            continue
        if _is_legacy_generated_point_placemark(placemark):
            continue

        coords_elem = point.find(".//kml:coordinates", KML_NS)
        if coords_elem is None or not coords_elem.text:
            continue
        coords_text = coords_elem.text.strip().split()[0]
        lon, lat, *_ = coords_text.split(",")

        name_elem = placemark.find(".//kml:name", KML_NS)
        name = name_elem.text.strip() if name_elem is not None and name_elem.text else f"Point {idx}"
        point_id = _extract_point_id_from_placemark(placemark) or _build_point_id(name, float(lon), float(lat))

        points.append({"id": point_id, "name": name, "lon": float(lon), "lat": float(lat)})

    azimuths: dict[str, int] = {}
    for idx, point in enumerate(points):
        point_id = point["id"]
        azimuths[point_id] = int(loaded_azimuths.get(point_id, (idx * 15) % 360)) % 360

    return ProjectState(
        points=points,
        azimuths=azimuths,
        forward=max(1, int(settings.get("forward") or 30)),
        backward=max(1, int(settings.get("backward") or 5)),
        side=max(1, int(settings.get("side") or 20)),
        color=settings.get("color", DEFAULT_COLOR),
    )


def zones_geojson(project: ProjectState) -> dict[str, Any]:
    features: list[dict[str, Any]] = []
    for point in project.points:
        point_id = point["id"]
        azimuth = int(project.azimuths.get(point_id, 0))
        ring = generate_rounded_shape_points(
            center_lon=point["lon"],
            center_lat=point["lat"],
            forward_meters=project.forward,
            backward_meters=project.backward,
            side_meters=project.side,
            azimuth_degrees=azimuth,
            num_points=72,
        )
        if ring:
            ring = ring + [ring[0]]
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {"id": point_id, "name": point["name"], "azimuth": azimuth},
            }
        )

    return {"type": "FeatureCollection", "features": features}


def apply_updates(project: ProjectState, updates: dict[str, Any]) -> ProjectState:
    if "azimuths" in updates:
        for point_id, az in updates["azimuths"].items():
            project.azimuths[point_id] = int(az) % 360
    if "forward" in updates:
        project.forward = max(1, int(updates["forward"]))
    if "backward" in updates:
        project.backward = max(1, int(updates["backward"]))
    if "side" in updates:
        project.side = max(1, int(updates["side"]))
    if "color" in updates and _is_valid_kml_color(updates["color"]):
        project.color = updates["color"].upper()
    return project


def save_project_to_kml(source_path: str, output_path: str, project: ProjectState) -> None:
    if os.path.abspath(source_path) != os.path.abspath(output_path):
        with open(source_path, "rb") as src:
            with open(output_path, "wb") as dst:
                dst.write(src.read())

    tree = ET.parse(output_path)
    root = tree.getroot()
    ET.register_namespace("", KML_URI)
    document = root.find(".//kml:Document", KML_NS)
    if document is None:
        raise ValueError("Document node not found in KML")

    _upsert_document_settings(document, project.forward, project.backward, project.side, project.color)
    _remove_legacy_generated_content(document)
    _remove_generated_sectors(document)
    _upsert_sector_style(document, project.color)

    for point in project.points:
        point_id = point["id"]
        name = point["name"]
        lon = point["lon"]
        lat = point["lat"]
        azimuth = int(project.azimuths.get(point_id, 0))

        placemark = ET.SubElement(document, _k("Placemark"))
        ET.SubElement(placemark, _k("name")).text = (
            f"{name} (F:{project.forward}m B:{project.backward}m L/R:{project.side}m, az={azimuth}deg)"
        )
        ET.SubElement(placemark, _k("styleUrl")).text = "#sectorStyle"

        ext = ET.SubElement(placemark, _k("ExtendedData"))
        _add_data_field(ext, "app_source", APP_SOURCE_TAG)
        _add_data_field(ext, "point_id", str(point_id))
        _add_data_field(ext, "azimuth", str(azimuth))

        polygon = ET.SubElement(placemark, _k("Polygon"))
        ET.SubElement(polygon, _k("altitudeMode")).text = "clampToGround"
        outer_boundary = ET.SubElement(polygon, _k("outerBoundaryIs"))
        linear_ring = ET.SubElement(outer_boundary, _k("LinearRing"))
        coords = ET.SubElement(linear_ring, _k("coordinates"))

        shape_points = generate_rounded_shape_points(
            center_lon=lon,
            center_lat=lat,
            forward_meters=project.forward,
            backward_meters=project.backward,
            side_meters=project.side,
            azimuth_degrees=azimuth,
            num_points=72,
        )
        if shape_points:
            shape_points = shape_points + [shape_points[0]]
        coords.text = " ".join(f"{x},{y},0" for x, y in shape_points)

    xml_str = ET.tostring(root, encoding="utf-8")
    parsed = minidom.parseString(xml_str)
    pretty_xml = parsed.toprettyxml(indent="  ")
    with open(output_path, "w", encoding="utf-8") as file:
        file.write(pretty_xml)


def build_project_payload(project: ProjectState) -> dict[str, Any]:
    return {
        "points": project.points,
        "azimuths": project.azimuths,
        "forward": project.forward,
        "backward": project.backward,
        "side": project.side,
        "color": project.color,
        "zones": zones_geojson(project),
    }


def unique_project_filename(original_name: str) -> str:
    base = os.path.basename(original_name)
    suffix = uuid.uuid4().hex[:8]
    return f"{suffix}_{base}"


def _extract_data_values(parent):
    values = {}
    if parent is None:
        return values
    for data in parent.findall("kml:Data", KML_NS):
        name = data.attrib.get("name")
        value_elem = data.find("kml:value", KML_NS)
        if name and value_elem is not None and value_elem.text is not None:
            values[name] = value_elem.text.strip()
    return values


def _extract_point_id_from_placemark(placemark):
    ext = placemark.find("kml:ExtendedData", KML_NS)
    values = _extract_data_values(ext)
    point_id = values.get("point_id")
    return point_id.strip() if point_id else None


def _extract_saved_azimuths(root):
    saved = {}
    for placemark in root.findall(".//kml:Placemark", KML_NS):
        if not _is_generated_sector_placemark(placemark):
            continue
        ext = placemark.find("kml:ExtendedData", KML_NS)
        values = _extract_data_values(ext)
        point_id = values.get("point_id")
        azimuth = _to_int_or_none(values.get("azimuth"))
        if point_id and azimuth is not None:
            saved[point_id] = azimuth
    return saved


def _extract_document_settings(root):
    doc = root.find(".//kml:Document", KML_NS)
    if doc is None:
        return {}
    ext = doc.find("kml:ExtendedData", KML_NS)
    values = _extract_data_values(ext)
    forward = _to_int_or_none(values.get("forward"))
    backward = _to_int_or_none(values.get("backward"))
    side = _to_int_or_none(values.get("side"))
    legacy_radius = _to_int_or_none(values.get("radius"))
    color = values.get("color")
    if forward is None and legacy_radius is not None:
        forward = legacy_radius
    if backward is None:
        backward = 5
    if side is None:
        side = 20
    if not _is_valid_kml_color(color):
        color = _extract_sector_style_color(doc) or DEFAULT_COLOR
    return {"forward": forward, "backward": backward, "side": side, "color": color.upper()}


def _extract_sector_style_color(document):
    for style in document.findall("kml:Style", KML_NS):
        if style.attrib.get("id") != "sectorStyle":
            continue
        poly_style = style.find("kml:PolyStyle", KML_NS)
        if poly_style is None:
            continue
        color_elem = poly_style.find("kml:color", KML_NS)
        if color_elem is not None and color_elem.text and _is_valid_kml_color(color_elem.text.strip()):
            return color_elem.text.strip().upper()
    return None


def _build_point_id(name, lon, lat):
    base = f"{name}|{lon:.8f}|{lat:.8f}"
    return f"pt_{hashlib.md5(base.encode('utf-8')).hexdigest()[:12]}"


def _to_int_or_none(value):
    if value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _is_valid_kml_color(value):
    if not isinstance(value, str):
        return False
    c = value.strip()
    return len(c) == 8 and all(ch in "0123456789ABCDEFabcdef" for ch in c)


def _k(tag_name):
    return f"{{{KML_URI}}}{tag_name}"


def _add_data_field(parent, field_name, field_value):
    data = ET.SubElement(parent, _k("Data"), name=field_name)
    ET.SubElement(data, _k("value")).text = field_value


def _find_or_create_extended_data(parent):
    ext = parent.find("kml:ExtendedData", KML_NS)
    if ext is None:
        ext = ET.SubElement(parent, _k("ExtendedData"))
    return ext


def _upsert_data_field(parent, field_name, field_value):
    for data in parent.findall("kml:Data", KML_NS):
        if data.attrib.get("name") == field_name:
            value_elem = data.find("kml:value", KML_NS)
            if value_elem is None:
                value_elem = ET.SubElement(data, _k("value"))
            value_elem.text = field_value
            return
    _add_data_field(parent, field_name, field_value)


def _upsert_document_settings(document, forward, backward, side, color_hex):
    ext = _find_or_create_extended_data(document)
    _upsert_data_field(ext, "app_source", APP_SOURCE_TAG)
    _upsert_data_field(ext, "forward", str(int(forward)))
    _upsert_data_field(ext, "backward", str(int(backward)))
    _upsert_data_field(ext, "side", str(int(side)))
    _upsert_data_field(ext, "color", color_hex.upper())


def _is_generated_sector_placemark(placemark):
    polygon = placemark.find("kml:Polygon", KML_NS)
    if polygon is None:
        return False
    ext = placemark.find("kml:ExtendedData", KML_NS)
    values = _extract_data_values(ext)
    return values.get("app_source") == APP_SOURCE_TAG


def _is_legacy_generated_point_placemark(placemark):
    point = placemark.find("kml:Point", KML_NS)
    if point is None:
        return False
    style_url = placemark.find("kml:styleUrl", KML_NS)
    style_text = style_url.text.strip() if style_url is not None and style_url.text else ""
    if style_text != "#pointStyle":
        return False
    ext = placemark.find("kml:ExtendedData", KML_NS)
    values = _extract_data_values(ext)
    return "point_id" in values and "azimuth" in values


def _remove_legacy_generated_content(document):
    for folder in list(document.findall("kml:Folder", KML_NS)):
        placemarks = folder.findall(".//kml:Placemark", KML_NS)
        if placemarks and all(
            _is_legacy_generated_point_placemark(pm) or _is_generated_sector_placemark(pm) for pm in placemarks
        ):
            document.remove(folder)

    point_style_used = False
    for placemark in document.findall(".//kml:Placemark", KML_NS):
        style_url = placemark.find("kml:styleUrl", KML_NS)
        style_text = style_url.text.strip() if style_url is not None and style_url.text else ""
        if style_text == "#pointStyle":
            point_style_used = True
            break
    if not point_style_used:
        for style in list(document.findall("kml:Style", KML_NS)):
            if style.attrib.get("id") == "pointStyle":
                document.remove(style)


def _remove_generated_sectors(document):
    for parent in [document] + list(document.findall(".//kml:Folder", KML_NS)):
        to_remove = []
        for pm in parent.findall("kml:Placemark", KML_NS):
            if _is_generated_sector_placemark(pm):
                to_remove.append(pm)
        for pm in to_remove:
            parent.remove(pm)


def _upsert_sector_style(document, color_hex):
    style = None
    for item in document.findall("kml:Style", KML_NS):
        if item.attrib.get("id") == "sectorStyle":
            style = item
            break
    if style is None:
        style = ET.SubElement(document, _k("Style"), id="sectorStyle")

    line_style = style.find("kml:LineStyle", KML_NS)
    if line_style is None:
        line_style = ET.SubElement(style, _k("LineStyle"))
    line_color = line_style.find("kml:color", KML_NS)
    if line_color is None:
        line_color = ET.SubElement(line_style, _k("color"))
    line_color.text = "ff000000"
    line_width = line_style.find("kml:width", KML_NS)
    if line_width is None:
        line_width = ET.SubElement(line_style, _k("width"))
    line_width.text = "2"

    poly_style = style.find("kml:PolyStyle", KML_NS)
    if poly_style is None:
        poly_style = ET.SubElement(style, _k("PolyStyle"))
    fill_color = poly_style.find("kml:color", KML_NS)
    if fill_color is None:
        fill_color = ET.SubElement(poly_style, _k("color"))
    fill_color.text = color_hex.upper()


def generate_rounded_shape_points(
    center_lon,
    center_lat,
    forward_meters,
    backward_meters,
    side_meters,
    azimuth_degrees,
    num_points=72,
):
    local_points = generate_rounded_shape_local_points(
        forward_meters=forward_meters,
        backward_meters=backward_meters,
        side_meters=side_meters,
        azimuth_degrees=azimuth_degrees,
        num_points=num_points,
    )
    lat_deg_to_m = 111000.0
    lon_deg_to_m = 111000.0 * math.cos(math.radians(center_lat))
    if abs(lon_deg_to_m) < 1e-9:
        lon_deg_to_m = 1e-9

    points = []
    for east_m, north_m in local_points:
        dlon = east_m / lon_deg_to_m
        dlat = north_m / lat_deg_to_m
        points.append((center_lon + dlon, center_lat + dlat))
    return points


def generate_rounded_shape_local_points(forward_meters, backward_meters, side_meters, azimuth_degrees, num_points=72):
    points = []
    az_rad = math.radians(azimuth_degrees)
    for i in range(num_points):
        theta = 2.0 * math.pi * i / num_points
        c = math.cos(theta)
        s = math.sin(theta)
        x_extent = forward_meters if c >= 0 else backward_meters
        denom = (c * c) / (x_extent * x_extent) + (s * s) / (side_meters * side_meters)
        r = 1.0 / math.sqrt(max(1e-12, denom))
        x_local = r * c
        y_local = r * s
        north_m = x_local * math.cos(az_rad) - y_local * math.sin(az_rad)
        east_m = x_local * math.sin(az_rad) + y_local * math.cos(az_rad)
        points.append((east_m, north_m))
    return points
