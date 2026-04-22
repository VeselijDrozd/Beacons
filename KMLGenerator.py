import xml.etree.ElementTree as ET
import math
from xml.dom import minidom


def parse_kml_coordinates(kml_file_path):
    """
    Читает KML файл и извлекает координаты из всех меток
    """
    # Пространство имен KML
    namespaces = {'kml': 'http://www.opengis.net/kml/2.2'}

    # Парсим XML
    tree = ET.parse(kml_file_path)
    root = tree.getroot()

    coordinates_list = []
    names_list = []

    # Ищем все точки (Placemark)
    for placemark in root.findall('.//kml:Placemark', namespaces):
        # Ищем координаты точки
        point = placemark.find('.//kml:Point', namespaces)
        if point is not None:
            coords_elem = point.find('.//kml:coordinates', namespaces)
            if coords_elem is not None and coords_elem.text:
                # Координаты обычно в формате "lon,lat,altitude"
                coords_text = coords_elem.text.strip()
                lon, lat, *alt = coords_text.split(',')

                # Получаем название метки (если есть)
                name_elem = placemark.find('.//kml:name', namespaces)
                name = name_elem.text if name_elem is not None else f"Точка {len(coordinates_list) + 1}"

                coordinates_list.append((float(lon), float(lat)))
                names_list.append(name)

    return coordinates_list, names_list


def create_circle_kml(coordinates_list, names_list, radius_meters, color_hex, output_filename):
    """
    Создает KML файл с кругами заданного радиуса
    color_hex: цвет в формате KML AABBGGRR (AA - прозрачность)
    """
    # Создаем корневой элемент
    kml = ET.Element('kml', xmlns='http://www.opengis.net/kml/2.2')
    document = ET.SubElement(kml, 'Document')

    # Стиль для кругов
    style = ET.SubElement(document, 'Style')
    style.set('id', 'circleStyle')

    # Стиль линии (обводка)
    line_style = ET.SubElement(style, 'LineStyle')
    line_color = ET.SubElement(line_style, 'color')
    line_color.text = 'ff000000'  # Черный цвет, полная непрозрачность
    line_width = ET.SubElement(line_style, 'width')
    line_width.text = '2'

    # Стиль заливки
    poly_style = ET.SubElement(style, 'PolyStyle')
    fill_color = ET.SubElement(poly_style, 'color')
    fill_color.text = color_hex  # Цвет с прозрачностью

    # Создаем круги для каждой точки
    for i, (lon, lat) in enumerate(coordinates_list):
        # Создаем Placemark для круга
        placemark = ET.SubElement(document, 'Placemark')

        # Имя (берем из исходной метки)
        name = ET.SubElement(placemark, 'name')
        name.text = f"{names_list[i]} ({radius_meters}м)"

        # Применяем стиль
        style_url = ET.SubElement(placemark, 'styleUrl')
        style_url.text = '#circleStyle'

        # Создаем полигон (круг)
        polygon = ET.SubElement(placemark, 'Polygon')

        # Настройки высоты
        altitude_mode = ET.SubElement(polygon, 'altitudeMode')
        altitude_mode.text = 'clampToGround'

        # Внешняя граница
        outer_boundary = ET.SubElement(polygon, 'outerBoundaryIs')
        linear_ring = ET.SubElement(outer_boundary, 'LinearRing')
        coordinates = ET.SubElement(linear_ring, 'coordinates')

        # Генерируем точки круга
        circle_points = generate_circle_points(lon, lat, radius_meters)

        # Форматируем координаты для KML
        coords_text = ' '.join([f"{p[0]},{p[1]},0" for p in circle_points])
        # Добавляем первую точку в конец, чтобы замкнуть круг
        coords_text += f" {circle_points[0][0]},{circle_points[0][1]},0"

        coordinates.text = coords_text

    # Красивое форматирование XML
    xml_str = ET.tostring(kml, encoding='utf-8')
    parsed = minidom.parseString(xml_str)
    pretty_xml = parsed.toprettyxml(indent='  ')

    # Сохраняем в файл
    with open(output_filename, 'w', encoding='utf-8') as f:
        f.write(pretty_xml)

    print(f"✅ Создан файл: {output_filename} с {len(coordinates_list)} кругами")


def generate_circle_points(center_lon, center_lat, radius_meters, num_points=72):
    """
    Генерирует точки окружности заданного радиуса в метрах
    Использует приближенную формулу для перевода метров в градусы
    """
    points = []

    # Константы для перевода метров в градусы
    # 1 градус широты примерно 111 км
    lat_deg_to_m = 111000
    # 1 градус долготы зависит от широты
    lon_deg_to_m = 111000 * math.cos(math.radians(center_lat))

    # Переводим радиус в градусы
    radius_deg_lat = radius_meters / lat_deg_to_m
    radius_deg_lon = radius_meters / lon_deg_to_m if lon_deg_to_m != 0 else radius_deg_lat

    # Генерируем точки по окружности
    for i in range(num_points):
        angle = 2 * math.pi * i / num_points
        dx = radius_deg_lon * math.cos(angle)
        dy = radius_deg_lat * math.sin(angle)

        point_lon = center_lon + dx
        point_lat = center_lat + dy
        points.append((point_lon, point_lat))

    return points


def main():
    # Настройки
    input_kml = "Ховрино.kml"  # ИМЯ ВАШЕГО ВХОДНОГО ФАЙЛА
    # input_kml = "metki.kml"

    print("🚀 Начинаем обработку KML файла...")

    try:
        # Читаем координаты из исходного файла
        coordinates, names = parse_kml_coordinates(input_kml)
        print(f"📊 Найдено меток: {len(coordinates)}")

        if len(coordinates) == 0:
            print("❌ В файле не найдено меток с координатами!")
            return

        # Создаем три KML файла с разными радиусами и цветами
        # Цвета в формате KML: AABBGGRR (первые два - прозрачность)
        # 7F = 50% прозрачности, FF = полная непрозрачность

        # Слой 1: 20м, зеленый
        create_circle_kml(
            coordinates,
            names,
            20,
            '3F00FF00',  # Зеленый с 25% прозрачностью
            'circles_20m_green.kml'
        )

        # Слой 2: 25м, оранжевый
        create_circle_kml(
            coordinates,
            names,
            25,
            '3F0080FF',  # Оранжевый (в KML это синий канал, но так получается оранжевый)
            'circles_25m_orange.kml'
        )

        # Слой 3: 30м, красный
        create_circle_kml(
            coordinates,
            names,
            30,
            '3F0000FF',  # Красный с 25% прозрачностью
            'circles_30m_red.kml'
        )

        print("\n🎉 Готово! Все файлы созданы.")
        print("📁 Файлы для импорта:")
        print("   - circles_20m_green.kml (зеленые круги 20м)")
        print("   - circles_25m_orange.kml (оранжевые круги 25м)")
        print("   - circles_30m_red.kml (красные круги 30м)")

    except FileNotFoundError:
        print(f"❌ Файл '{input_kml}' не найден!")
        print("Убедитесь, что файл находится в той же папке, что и скрипт")
    except Exception as e:
        print(f"❌ Ошибка: {e}")


if __name__ == "__main__":
    main()