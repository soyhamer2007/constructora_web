"""Credencial imprimible; el QR mantiene el identificador del lector existente."""
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import qrcode
from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, KeepInFrame


def generar_fotocheck(trabajador):
    archivo = BytesIO()
    pdf = canvas.Canvas(archivo, pagesize=A4)
    pdf.setTitle(f'Fotocheck - {trabajador}')
    pdf.setAuthor('IIC INGENIEROS E.I.R.L.')
    ancho, alto = 54 * mm, 86 * mm
    x, y = (A4[0] - ancho) / 2, (A4[1] - alto) / 2
    oscuro, oro = colors.HexColor('#253f48'), colors.HexColor('#c9aa70')
    pdf.setFillColor(colors.white)
    pdf.setStrokeColor(colors.HexColor('#d7dedf'))
    pdf.roundRect(x, y, ancho, alto, 3 * mm, fill=1)
    pdf.setFillColor(oscuro)
    pdf.roundRect(x, y + alto - 21 * mm, ancho, 21 * mm, 3 * mm, fill=1, stroke=0)
    pdf.rect(x, y + alto - 21 * mm, ancho, 4 * mm, fill=1, stroke=0)
    pdf.setFillColor(oro)
    pdf.rect(x, y + alto - 22 * mm, ancho, 1 * mm, fill=1, stroke=0)
    # Banda de área y pie, separados del espacio blanco de lectura del QR.
    pdf.setFillColor(colors.HexColor('#f3eee3'))
    pdf.roundRect(x+4*mm, y+31*mm, ancho-8*mm, 6*mm, 1*mm, fill=1, stroke=0)
    pdf.setFillColor(colors.HexColor('#eef3f1'))
    pdf.rect(x+0.5*mm, y+0.5*mm, ancho-1*mm, 5*mm, fill=1, stroke=0)
    pdf.setStrokeColor(colors.HexColor('#b8c5c0'))
    pdf.setLineWidth(0.3)
    for cx in (x, x+ancho):
        for cy in (y, y+alto):
            dx = -1 if cx == x else 1
            dy = -1 if cy == y else 1
            pdf.line(cx+dx*2*mm, cy, cx+dx*5*mm, cy)
            pdf.line(cx, cy+dy*2*mm, cx, cy+dy*5*mm)
    logo = Path(settings.BASE_DIR) / 'img' / 'logo.png'
    if logo.is_file():
        pdf.setFillColor(colors.white)
        pdf.roundRect(x + 4*mm, y + alto - 15*mm, 12*mm, 11*mm, 1*mm, fill=1, stroke=0)
        pdf.drawImage(ImageReader(str(logo)), x+5*mm, y+alto-14*mm, 10*mm, 9*mm, preserveAspectRatio=True, anchor='c', mask='auto')
    pdf.setFillColor(colors.white)
    pdf.setFont('Helvetica-Bold', 8)
    pdf.drawString(x+18*mm, y+alto-9*mm, 'IIC INGENIEROS')
    pdf.setFont('Helvetica', 6)
    pdf.drawString(x+18*mm, y+alto-13*mm, 'E.I.R.L.')
    pdf.setFont('Helvetica', 5.5)
    pdf.drawCentredString(x+ancho/2, y+alto-18*mm, 'CREDENCIAL DE PERSONAL')

    def bloque(texto, desde_abajo, altura, tam=9, negrita=False):
        estilo = ParagraphStyle('dato', fontName='Helvetica-Bold' if negrita else 'Helvetica',
                                fontSize=tam, leading=tam*1.2, alignment=1, textColor=oscuro,
                                splitLongWords=True)
        contenido = KeepInFrame(ancho-8*mm, altura*mm, [Paragraph(escape(str(texto)), estilo)], mode='shrink')
        contenido.wrapOn(pdf, ancho-8*mm, altura*mm)
        contenido.drawOn(pdf, x+4*mm, y+desde_abajo*mm)

    bloque(str(trabajador), 49, 12, 11, True)
    bloque(trabajador.cargo, 42, 6, 8)
    bloque(f'DNI  {trabajador.dni}', 37, 4, 8, True)
    bloque('PERSONAL DE OBRA' if trabajador.tipo_trabajador == 'obra' else 'OFICINA ADMINISTRATIVA', 32, 4, 6.5)
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4)
    qr.add_data(str(trabajador.pk)); qr.make(fit=True)
    imagen = BytesIO(); qr.make_image().save(imagen, format='PNG'); imagen.seek(0)
    pdf.drawImage(ImageReader(imagen), x+(ancho-25*mm)/2, y+6*mm, 25*mm, 25*mm)
    bloque(f'ID {trabajador.pk}  ·  {trabajador.get_estado_display()}', 3, 3, 6)
    pdf.setFillColor(oscuro); pdf.setFont('Helvetica-Bold', 12)
    pdf.drawCentredString(A4[0]/2, y+alto+20*mm, 'Fotocheck de identificación')
    pdf.setFont('Helvetica', 9)
    pdf.drawCentredString(A4[0]/2, y-14*mm, 'Imprimir al 100 % / tamaño real. Credencial de 54 × 86 mm.')
    pdf.setFont('Helvetica', 8)
    pdf.drawCentredString(A4[0]/2, y-20*mm, 'Uso personal. Presentar el QR para registrar entrada o salida.')
    pdf.showPage(); pdf.save()
    return archivo.getvalue()
