"""
图像脱敏模块 - 支持人脸、车牌、表格区域的模糊处理
"""
import os
import uuid
import numpy as np
from PIL import Image, ImageFilter, ImageDraw, ImageFont
import cv2


class ImageDesensitizer:
    """图像智能脱敏处理器"""
    
    def __init__(self, output_dir):
        self.output_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)
    
    def blur_region(self, img, x, y, w, h, strength=50):
        """对指定区域进行高斯模糊（增强版）"""
        # 确保坐标在图像范围内
        x1, y1 = max(0, int(x)), max(0, int(y))
        x2, y2 = min(img.width, int(x + w)), min(img.height, int(y + h))
        
        if x2 <= x1 or y2 <= y1:
            return
        
        # 提取区域并执行更强力的模糊
        region = img.crop((x1, y1, x2, y2))
        # 增加模糊半径，确保演示时看不清内容
        blurred = region.filter(ImageFilter.GaussianBlur(radius=strength))
        img.paste(blurred, (x1, y1))
    
    def detect_faces(self, img_array):
        """检测图像中的人脸，返回人脸区域列表 [(x, y, w, h), ...]"""
        # 加载预训练的人脸检测模型
        face_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
        )
        
        gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
        # 优化参数：降低 scaleFactor 和 minNeighbors 以捕获更多潜在人脸
        faces = face_cascade.detectMultiScale(
            gray, scaleFactor=1.05, minNeighbors=3, minSize=(20, 20)
        )
        
        return [(x, y, w, h) for x, y, w, h in faces]
    
    def detect_license_plates(self, img_array):
        """使用多种方法检测车牌区域"""
        plates = []

        # 方法1: HSV颜色检测
        hsv = cv2.cvtColor(img_array, cv2.COLOR_RGB2HSV)

        # 检测蓝色车牌（常见民用车牌）
        lower_blue = np.array([100, 50, 50])
        upper_blue = np.array([130, 255, 255])
        mask_blue = cv2.inRange(hsv, lower_blue, upper_blue)

        # 检测黄色车牌
        lower_yellow = np.array([15, 50, 50])
        upper_yellow = np.array([35, 255, 255])
        mask_yellow = cv2.inRange(hsv, lower_yellow, upper_yellow)

        # 检测绿色车牌（新能源）
        lower_green = np.array([35, 50, 50])
        upper_green = np.array([85, 255, 255])
        mask_green = cv2.inRange(hsv, lower_green, upper_green)

        # 合并掩码
        mask = cv2.bitwise_or(cv2.bitwise_or(mask_blue, mask_yellow), mask_green)

        # 形态学操作
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

        # 找轮廓
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            # 车牌通常是长方形，宽高比在2-5之间
            aspect_ratio = w / h if h > 0 else 0
            if 2 < aspect_ratio < 6 and w > 40 and h > 12:
                plates.append((max(0, x - 8), max(0, y - 5), min(img_array.shape[1] - x, w + 16), min(img_array.shape[0] - y, h + 10)))

        # 方法2: 使用边缘检测找矩形区域
        gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
        blurred = cv2.bilateralFilter(gray, 11, 17, 17)
        edged = cv2.Canny(blurred, 30, 200)

        # 找轮廓
        contours2, _ = cv2.findContours(edged.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        for contour in contours2:
            peri = cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, 0.02 * peri, True)

            # 如果是四边形，可能是车牌
            if len(approx) == 4:
                x, y, w, h = cv2.boundingRect(contour)
                aspect_ratio = w / h if h > 0 else 0
                area = w * h
                img_area = img_array.shape[0] * img_array.shape[1]

                # 过滤条件：合理的宽高比和大小
                if 1.5 < aspect_ratio < 6 and 1000 < area < img_area * 0.1 and w > 60:
                    # 检查这个区域是否有车牌颜色
                    roi = img_array[y:y+h, x:x+w]
                    roi_hsv = cv2.cvtColor(roi, cv2.COLOR_RGB2HSV)

                    # 检查是否有蓝色、黄色或绿色
                    has_color = (
                        np.sum(cv2.inRange(roi_hsv, lower_blue, upper_blue)) > 100 or
                        np.sum(cv2.inRange(roi_hsv, lower_yellow, upper_yellow)) > 100 or
                        np.sum(cv2.inRange(roi_hsv, lower_green, upper_green)) > 100
                    )

                    if has_color:
                        plates.append((max(0, x - 5), max(0, y - 5), min(img_array.shape[1] - x, w + 10), min(img_array.shape[0] - y, h + 10)))

        # 去重重叠的检测框
        plates = self._merge_overlapping_boxes(plates)

        return plates

    def _merge_overlapping_boxes(self, boxes, overlap_thresh=0.5):
        """合并重叠的检测框"""
        if not boxes:
            return []

        # 按面积从大到小排序
        boxes = sorted(boxes, key=lambda b: b[2] * b[3], reverse=True)
        keep = []

        for box in boxes:
            is_overlap = False
            for kept in keep:
                # 计算IoU
                x1 = max(box[0], kept[0])
                y1 = max(box[1], kept[1])
                x2 = min(box[0] + box[2], kept[0] + kept[2])
                y2 = min(box[1] + box[3], kept[1] + kept[3])

                inter = max(0, x2 - x1) * max(0, y2 - y1)
                box_area = box[2] * box[3]
                kept_area = kept[2] * kept[3]
                union = box_area + kept_area - inter

                if inter / union > overlap_thresh:
                    is_overlap = True
                    break

            if not is_overlap:
                keep.append(box)

        return keep
    
    def detect_tables(self, img_array):
        """检测图像中的表格区域"""
        tables = []
        
        # 转换为灰度图
        gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
        
        # 边缘检测
        edges = cv2.Canny(gray, 50, 150)
        
        # 霍夫变换检测直线
        lines = cv2.HoughLinesP(
            edges, rho=1, theta=np.pi/180,
            threshold=80, minLineLength=50, maxLineGap=10
        )
        
        if lines is None:
            return tables
        
        # 找出水平和垂直线
        horizontal_lines = []
        vertical_lines = []
        
        for line in lines:
            x1, y1, x2, y2 = line[0]
            if abs(y2 - y1) < abs(x2 - x1) * 0.1:  # 水平线
                horizontal_lines.append((min(y1, y2), max(y1, y2)))
            elif abs(x2 - x1) < abs(y2 - y1) * 0.1:  # 垂直线
                vertical_lines.append((min(x1, x2), max(x1, x2)))
        
        if len(horizontal_lines) >= 2 and len(vertical_lines) >= 2:
            # 找到表格边界
            h_sorted = sorted(horizontal_lines)
            v_sorted = sorted(vertical_lines)
            
            for i in range(len(h_sorted) - 1):
                y_top = h_sorted[i][0]
                y_bottom = h_sorted[i + 1][1]
                
                for j in range(len(v_sorted) - 1):
                    x_left = v_sorted[j][0]
                    x_right = v_sorted[j + 1][1]
                    
                    # 过滤掉太小的区域
                    if (x_right - x_left) > 100 and (y_bottom - y_top) > 30:
                        tables.append((x_left, y_top, x_right - x_left, y_bottom - y_top))
        
        return tables
    
    def add_mask_box(self, img, x, y, w, h, label="敏感区域"):
        """添加马赛克标记框"""
        draw = ImageDraw.Draw(img)
        
        # 绘制红色边框
        border_color = (255, 0, 0)
        for i in range(2):
            draw.rectangle([x - i, y - i, x + w + i, y + h + i], outline=border_color)
        
        # 添加标签背景
        try:
            font = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 12)
        except:
            font = ImageFont.load_default()
        
        text_bbox = draw.textbbox((0, 0), label, font=font)
        text_w = text_bbox[2] - text_bbox[0]
        text_h = text_bbox[3] - text_bbox[1]
        
        # 标签背景
        label_x, label_y = x, y - text_h - 4
        if label_y < 0:
            label_y = y + h + 2
        
        draw.rectangle([label_x, label_y, label_x + text_w + 8, label_y + text_h + 4], fill=(255, 0, 0))
        draw.text((label_x + 4, label_y + 2), label, fill=(255, 255, 255), font=font)
    
    def process_image(self, image_path, options=None):
        """
        处理图像，返回脱敏结果
        options: dict, 包含:
            - detect_faces: bool, 是否检测人脸
            - detect_plates: bool, 是否检测车牌
            - detect_tables: bool, 是否检测表格
            - blur_strength: int, 模糊强度
            - add_labels: bool, 是否添加标记
        """
        options = options or {}
        detect_faces = options.get('detect_faces', True)
        detect_plates = options.get('detect_plates', True)
        detect_tables = options.get('detect_tables', True)
        blur_strength = options.get('blur_strength', 25)
        add_labels = options.get('add_labels', True)
        
        # 读取图像
        pil_img = Image.open(image_path)
        if pil_img.mode != 'RGB':
            pil_img = pil_img.convert('RGB')
        
        # 转换为numpy数组供OpenCV使用
        cv_img = np.array(pil_img)
        cv_img = cv2.cvtColor(cv_img, cv2.COLOR_RGB2BGR)
        cv_img_rgb = cv2.cvtColor(cv_img, cv2.COLOR_BGR2RGB)
        
        detected_regions = []
        
        # 检测人脸（提高灵敏度）
        if detect_faces:
            faces = self.detect_faces(cv_img_rgb)
            for (x, y, w, h) in faces:
                # 稍微扩大一点范围，确保边缘也能遮住
                pad = 10
                self.blur_region(pil_img, x - pad, y - pad, w + 2*pad, h + 2*pad, blur_strength)
                detected_regions.append({'type': 'face', 'x': x, 'y': y, 'w': w, 'h': h})
        
        # 检测车牌
        if detect_plates:
            plates = self.detect_license_plates(cv_img_rgb)
            for (x, y, w, h) in plates:
                self.blur_region(pil_img, x, y, w, h, blur_strength)
                detected_regions.append({'type': 'plate', 'x': x, 'y': y, 'w': w, 'h': h})
        
        # 检测表格
        if detect_tables:
            tables = self.detect_tables(cv_img_rgb)
            for (x, y, w, h) in tables[:5]:  # 最多处理5个表格
                self.blur_region(pil_img, x, y, w, h, blur_strength)
                detected_regions.append({'type': 'table', 'x': x, 'y': y, 'w': w, 'h': h})
        
        # 添加标记标签
        if add_labels:
            for region in detected_regions:
                label = {'face': '人脸', 'plate': '车牌', 'table': '表格'}.get(region['type'], '敏感信息')
                self.add_mask_box(pil_img, region['x'], region['y'], region['w'], region['h'], label)
        
        # 保存脱敏后的图像
        filename = os.path.basename(image_path)
        name, ext = os.path.splitext(filename)
        output_filename = f"{uuid.uuid4().hex[:8]}_{name}_desensitized{ext}"
        output_path = os.path.join(self.output_dir, output_filename)
        
        pil_img.save(output_path, quality=95)
        
        return {
            'original_path': image_path,
            'desensitized_path': output_path,
            'regions_count': len(detected_regions),
            'detected_regions': detected_regions,
            'filename': output_filename
        }


def desensitize_image(image_path, output_dir, options=None):
    """便捷函数：对单张图像进行脱敏处理"""
    desensitizer = ImageDesensitizer(output_dir)
    return desensitizer.process_image(image_path, options)


def desensitize_images_in_case(case_id, case_dir, output_dir, options=None):
    """对案例目录中的所有图像进行脱敏处理"""
    desensitizer = ImageDesensitizer(output_dir)
    results = []
    
    image_extensions = {'.jpg', '.jpeg', '.png', '.bmp', '.gif', '.tiff', '.webp'}
    
    if not os.path.exists(case_dir):
        return results
    
    for filename in os.listdir(case_dir):
        ext = os.path.splitext(filename)[1].lower()
        if ext not in image_extensions:
            continue
        
        file_path = os.path.join(case_dir, filename)
        if os.path.isfile(file_path):
            result = desensitizer.process_image(file_path, options)
            result['original_filename'] = filename
            results.append(result)
    
    return results
