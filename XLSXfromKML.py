import xml.etree.ElementTree as ET
import requests
import os
import re
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment, Font
import openpyxl
from PIL import Image as PILImage
import io


def parse_kml_places(kml_file_path):
    """
    Читает KML файл и извлекает данные из меток
    """
    namespaces = {'kml': 'http://www.opengis.net/kml/2.2'}

    tree = ET.parse(kml_file_path)
    root = tree.getroot()

    places = []

    for placemark in root.findall('.//kml:Placemark', namespaces):
        place_data = {}

        # Название метки
        name_elem = placemark.find('.//kml:name', namespaces)
        place_data['name'] = name_elem.text.strip() if name_elem is not None and name_elem.text else "Без названия"

        # Описание (HTML с картинкой)
        desc_elem = placemark.find('.//kml:description', namespaces)
        place_data['description'] = desc_elem.text if desc_elem is not None else ""

        # Координаты из Point
        point = placemark.find('.//kml:Point', namespaces)
        if point is not None:
            coords_elem = point.find('.//kml:coordinates', namespaces)
            if coords_elem is not None and coords_elem.text:
                coords_text = coords_elem.text.strip()
                lon, lat, *alt = coords_text.split(',')
                place_data['longitude'] = float(lon)
                place_data['latitude'] = float(lat)
            else:
                continue
        else:
            continue

        # Извлекаем данные из ExtendedData
        extended_data = {}
        for data in placemark.findall('.//kml:ExtendedData/kml:Data', namespaces):
            name = data.get('name')
            value_elem = data.find('.//kml:value', namespaces)
            if name and value_elem is not None and value_elem.text:
                extended_data[name] = value_elem.text.strip()

        place_data['extended'] = extended_data

        # Ищем ссылки на картинки ТОЛЬКО в description
        image_urls = []
        if place_data['description']:
            # Ищем src="..." в тегах img
            img_pattern = r'src="(https?://[^"]*mymaps\.usercontent\.google[^"]*)"'
            found_urls = re.findall(img_pattern, place_data['description'])
            image_urls = list(set(found_urls))

        place_data['image_urls'] = image_urls
        places.append(place_data)

    return places


def download_and_resize_image(url, output_folder, place_name, index, target_height=1200):
    """
    Скачивает изображение, изменяет размер до заданной высоты (ширина пропорционально)
    """
    try:
        os.makedirs(output_folder, exist_ok=True)

        # Формируем безопасное имя файла
        safe_name = re.sub(r'[\\/*?:"<>|]', "", place_name)
        safe_name = safe_name[:50].replace(' ', '_')

        # Сохраняем как JPG
        filename = f"{safe_name}_{index}.jpg"
        filepath = os.path.join(output_folder, filename)

        # Если уже есть, возвращаем путь
        if os.path.exists(filepath):
            print(f"  ⏩ Уже есть: {filename}")
            return filepath

        # Заголовки для запроса
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
            'Referer': 'https://mymaps.google.com/',
        }

        # Скачиваем
        response = requests.get(url, headers=headers, timeout=30, stream=True)
        response.raise_for_status()

        # Проверяем, что это изображение
        content_type = response.headers.get('content-type', '')
        if 'image' not in content_type:
            print(f"  ⚠️ Не изображение: {content_type}")
            return None

        # Открываем изображение через PIL
        img_data = response.content
        img = PILImage.open(io.BytesIO(img_data))

        # Вычисляем новую ширину пропорционально высоте
        original_width, original_height = img.size
        aspect_ratio = original_width / original_height
        new_width = int(target_height * aspect_ratio)

        # Изменяем размер с высоким качеством
        new_size = (new_width, target_height)
        img = img.resize(new_size, PILImage.Resampling.LANCZOS)

        # Конвертируем в RGB если нужно
        if img.mode in ('RGBA', 'P'):
            img = img.convert('RGB')

        # Сохраняем с высоким качеством
        img.save(filepath, 'JPEG', quality=95, optimize=True)

        print(f"  ✅ Скачано: {filename} (размер {new_width}x{target_height})")
        return filepath

    except Exception as e:
        print(f"  ❌ Ошибка при обработке: {e}")
        return None


def insert_image_into_cell(ws, image_path, row, col):
    """
    Вставляет изображение в ячейку с автоматическим масштабированием
    """
    try:
        if not image_path or not os.path.exists(image_path):
            return False

        # Открываем изображение для определения размера
        with PILImage.open(image_path) as img:
            img_width, img_height = img.size

        # Масштабируем для отображения в Excel (но сохраняем пропорции)
        # Excel может отображать картинки до ~400px хорошо,
        # но сама картинка остаётся большого размера
        display_height = 250  # Высота отображения в Excel
        display_width = int(img_width * (display_height / img_height))

        # Открываем для вставки
        img_excel = XLImage(image_path)
        img_excel.width = display_width
        img_excel.height = display_height

        # Вставляем изображение
        cell_address = f'{get_column_letter(col)}{row}'
        ws.add_image(img_excel, cell_address)

        # Настраиваем ячейку под размер отображения
        ws.row_dimensions[row].height = display_height + 10  # Немного запаса
        # Ширина колонки в Excel (приблизительно)
        ws.column_dimensions[get_column_letter(col)].width = display_width / 7

        return True
    except Exception as e:
        print(f"    ⚠️ Ошибка вставки: {e}")
        return False


def create_excel_with_embedded_images(places_data, images_folder, output_excel):
    """
    Создаёт Excel файл с большими картинками
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Фили с фотографиями"

    # Заголовки
    headers = [
        '№ п/п',
        'Наименование',
        'Название метки',
        'Широта',
        'Долгота',
        'Координаты',
        'Фотография (1200px по высоте)'
    ]

    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = Font(bold=True, size=12)
        cell.alignment = Alignment(horizontal='center')

    # Устанавливаем ширину колонок (колонка с фото будет автоматически)
    ws.column_dimensions['A'].width = 8  # № п/п
    ws.column_dimensions['B'].width = 25  # Наименование
    ws.column_dimensions['C'].width = 30  # Название метки
    ws.column_dimensions['D'].width = 12  # Широта
    ws.column_dimensions['E'].width = 12  # Долгота
    ws.column_dimensions['F'].width = 25  # Координаты

    # Заполняем данные
    successful_images = 0

    for row_idx, place in enumerate(places_data, 2):
        extended = place.get('extended', {})

        # Текстовые данные
        ws.cell(row=row_idx, column=1, value=extended.get('№ п/п', ''))
        ws.cell(row=row_idx, column=2, value=extended.get('Наименование', ''))
        ws.cell(row=row_idx, column=3, value=place['name'])
        ws.cell(row=row_idx, column=4, value=place.get('latitude', ''))
        ws.cell(row=row_idx, column=5, value=place.get('longitude', ''))
        ws.cell(row=row_idx, column=6, value=extended.get('Координаты', ''))

        # Большая картинка в колонке G
        if place.get('downloaded_images') and place['downloaded_images'][0]:
            img_path = place['downloaded_images'][0]

            # Вставляем картинку
            success = insert_image_into_cell(ws, img_path, row_idx, 7)
            if success:
                successful_images += 1
        else:
            # Если нет картинки
            cell = ws.cell(row=row_idx, column=7, value="📷 нет фото")
            cell.alignment = Alignment(horizontal='center', vertical='center')
            cell.font = Font(color="888888", italic=True)
            ws.row_dimensions[row_idx].height = 30

    # Добавляем информацию
    ws.cell(row=len(places_data) + 3, column=1,
            value="Примечание: все фотографии сохранены в папке 'downloaded_images' в оригинальном размере (1200px по высоте)")
    ws.cell(row=len(places_data) + 3, column=1).font = Font(italic=True, size=10)

    wb.save(output_excel)
    return successful_images


def main():
    # НАСТРОЙКИ
    input_kml = "Фили.xlsx.kml"  # Имя вашего KML файла
    images_folder = "downloaded_images"  # Папка для картинок
    output_excel = "Фили_с_большими_фото.xlsx"  # Итоговый Excel

    print("🚀 Начинаем обработку KML файла...")
    print("=" * 80)
    print("📸 СОЗДАЁМ БОЛЬШИЕ ФОТОГРАФИИ (1200px по высоте, ширина пропорционально)")
    print("🚫 Колонка со ссылками УБРАНА")
    print("=" * 80)

    try:
        # 1. Парсим KML
        print("\n📊 Читаем метки из KML...")
        places = parse_kml_places(input_kml)
        print(f"   Найдено меток: {len(places)}")

        if len(places) == 0:
            print("❌ В файле не найдено меток!")
            return

        # 2. Статистика по картинкам
        places_with_images = sum(1 for p in places if p['image_urls'])
        total_urls = sum(len(p['image_urls']) for p in places)

        print(f"\n📸 Найдено картинок:")
        print(f"   - Меток с фотографиями: {places_with_images} из {len(places)}")
        print(f"   - Всего фотографий: {total_urls}")

        # 3. Скачиваем и обрабатываем картинки
        print("\n📥 Скачиваем фотографии (1200px по высоте)...")

        downloaded_count = 0
        for i, place in enumerate(places, 1):
            print(f"\n📍 [{i}/{len(places)}] {place['name']}")

            if place['image_urls']:
                print(f"   🖼️ Найдено фотографий: {len(place['image_urls'])}")
                downloaded = []

                for idx, url in enumerate(place['image_urls'], 1):
                    print(f"   Обработка {idx}/{len(place['image_urls'])}...")
                    thumb_path = download_and_resize_image(
                        url, images_folder, place['name'], idx,
                        target_height=1200  # Высота 1200 пикселей
                    )
                    downloaded.append(thumb_path)
                    if thumb_path:
                        downloaded_count += 1

                place['downloaded_images'] = downloaded
            else:
                print("   Нет фотографий")
                place['downloaded_images'] = []

        # 4. Создаём Excel с большими картинками
        print("\n" + "=" * 80)
        print("📝 Создаём Excel с большими фотографиями...")

        successful = create_excel_with_embedded_images(places, images_folder, output_excel)

        # 5. Итоги
        print("\n" + "=" * 80)
        print("🎉 ВСЁ ГОТОВО!")
        print(f"📁 Папка с фотографиями: {images_folder}/")
        print(f"   - Скачано фотографий: {downloaded_count} из {total_urls}")
        print(f"   - Каждая фотография: 1200px по высоте, ширина пропорциональна")
        print(f"   - Формат: JPG с качеством 95%")
        print(f"📊 Excel файл: {output_excel}")
        print(f"   - Фотографий вставлено в ячейки: {successful}")

        if downloaded_count < total_urls:
            print("\n⚠️ Не все фотографии удалось скачать.")
            print("   Но те, что скачались, уже вставлены в Excel.")
        else:
            print("\n✅ ВСЕ фотографии успешно скачаны и вставлены!")

        print("\n📌 Для пользователей:")
        print("   - Фотографии в колонке G имеют высоту 1200px (оригинальный размер)")
        print("   - В Excel они отображаются с высотой ~250px для удобства просмотра")
        print("   - При необходимости можно открыть оригинал из папки 'downloaded_images'")
        print("   - Файлы имеют правильное расширение .jpg, всё готово к использованию")

    except FileNotFoundError:
        print(f"❌ Файл '{input_kml}' не найден!")
        print("👉 Убедитесь, что файл находится в той же папке, что и скрипт")
    except Exception as e:
        print(f"❌ Ошибка: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    # Проверяем наличие библиотек
    try:
        from PIL import Image
    except ImportError:
        print("❌ Не установлена библиотека PIL. Установите: pip install Pillow")
        exit(1)

    main()