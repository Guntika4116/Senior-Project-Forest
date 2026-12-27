from PIL import Image
from my_ocr import ocr_image

img = Image.open("samples/mock_table.jpeg")
print(ocr_image(img))