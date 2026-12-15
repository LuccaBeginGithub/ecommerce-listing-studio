from hashlib import sha256
from pathlib import Path


def identity(image):
    value = str(image.get('path') or image.get('url') or image.get('sha256',''))
    return sha256(value.encode()).hexdigest()[:20]


def assets(item):
    return [
        {**photo,'id':identity(photo),'group':group,'index':index}
        for group, photos in [('source',item['source']['images']),('generated',item['media']['generated'])]
        for index, photo in enumerate(photos)
    ]


def ordered(item, locale=None):
    photos = {image['id']:image for image in assets(item)}
    ids = item['media'].get('order',[])
    removed = set(item['media'].get('removed',[]))
    return [
        photos[key] for key in dict.fromkeys([*ids,*photos])
        if key in photos and key not in removed and (locale is None or photos[key].get('language') in (None,locale))
    ]


def eligible(photo, platform):
    if photo.get('marketing'):
        return False
    if photo.get('kind') == 'generated':
        return photo.get('reviewed') is True
    return True


def text_image(source, dest, caption):
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    with Image.open(source) as opened:
        base=ImageOps.exif_transpose(opened).convert('RGB')
        base.load()
    width,height=base.size
    if width<200 or height<200:
        raise ValueError('请使用至少 200 × 200 像素的底图。')
    padding=max(20,width//20)
    font_path=next((p for p in (
        '/System/Library/Fonts/PingFang.ttc',
        '/System/Library/Fonts/Supplemental/Arial.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        'C:/Windows/Fonts/arial.ttf',
    ) if Path(p).is_file()),None)
    font_size=max(20,width//17)
    font=ImageFont.truetype(font_path,font_size) if font_path else ImageFont.load_default(size=font_size)
    lines=[]
    remaining=''
    for char in caption:
        if font.getlength(remaining+char)>width-2*padding:
            lines.append(remaining.strip())
            remaining=char
        else:
            remaining+=char
    if remaining:
        lines.append(remaining.strip())
    line_height=int(font_size*1.25)
    footer=padding*2+line_height*len(lines)
    canvas=Image.new('RGB',(width,height+footer),'#f4f0e9')
    canvas.paste(base,(0,0))
    draw=ImageDraw.Draw(canvas)
    for index,line in enumerate(lines):
        draw.text((padding,height+padding+index*line_height),line,font=font,fill='#132322')
    canvas.save(dest,format='PNG')
    return sha256(dest.read_bytes()).hexdigest()
