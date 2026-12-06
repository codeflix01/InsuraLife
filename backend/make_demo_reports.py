"""Make strictly synthetic, labelled samples and demo issuer ledger.
Run: python make_demo_reports.py
"""
from pathlib import Path
import json, hashlib, io
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from docx import Document
import qrcode
from verification import ISSUERS, signature, canonical, LEDGER_PATH, MATERIAL_FIELDS

OUT=Path(__file__).resolve().parent.parent/'sample-reports'
OUT.mkdir(parents=True,exist_ok=True)

baseline={
 'ISSUER_ID':'DEMO-LAB-01','ISSUER_NAME':ISSUERS['DEMO-LAB-01']['name'],
 'REPORT_ID':'LAB-BASELINE-001','PATIENT_ID':'DEMO-24','REPORT_KIND':'BASELINE',
 'ISSUED_AT':'2025-11-20','EVENT':'NONE','HB':'13.8','HBA1C':'5.4','LDL':'92','SBP':'118'
}
event={
 'ISSUER_ID':'DEMO-HOSP-01','ISSUER_NAME':ISSUERS['DEMO-HOSP-01']['name'],
 'REPORT_ID':'HOSP-CARDIAC-001','PATIENT_ID':'DEMO-24','REPORT_KIND':'EVENT',
 'ISSUED_AT':'2026-11-01','EVENT':'CARDIAC_EVENT','HB':'13.2','HBA1C':'5.8','LDL':'149','SBP':'142'
}

ledger={}
for fields in [baseline,event]:
    ledger[fields['REPORT_ID']]={'issuer_id':fields['ISSUER_ID'],'hash':hashlib.sha256(canonical(fields).encode()).hexdigest(),
                                'source':'synthetic trusted issuer issuance record (not a real lab verification API)'}
LEDGER_PATH.write_text(json.dumps(ledger,indent=2),encoding='utf8')

def generate_pdf(filename, fields=None, blank=False, title='SYNTHETIC MEDICAL RECORD'):
    p=OUT/filename
    c=canvas.Canvas(str(p),pagesize=(595,842))
    if blank:
        # A genuinely blank PDF page: no training banner, footer, metadata-like
        # visible wording, illustrations or invisible text layer. This makes
        # the invalid-document example convincing to examiners.
        c.showPage()
        c.save()
        return
    c.setFillColor(HexColor('#f6fbfb')); c.rect(0,0,595,842,fill=1,stroke=0)
    c.setFillColor(HexColor('#136C6A')); c.roundRect(38,737,519,66,15,fill=1,stroke=0)
    c.setFillColorRGB(1,1,1);c.setFont('Helvetica-Bold',17);c.drawString(58,774,'INSURALIFE | TRAINING DOCUMENT')
    c.setFont('Helvetica',10);c.drawString(58,754,'SYNTHETIC • NOT ISSUED BY A REAL LABORATORY')
    if fields is not None:
        c.setFillColor(HexColor('#1e3445'));c.setFont('Helvetica-Bold',15);c.drawString(52,700,title)
        c.setFont('Helvetica',10)
        y=668
        for k in MATERIAL_FIELDS:
            v=str(fields.get(k,''))
            if v:
                c.drawString(55,y, f'{k}: {v}')
                y-=25
        c.setFont('Helvetica',7)
        c.drawString(55,y-8,'SIGNATURE: '+fields.get('SIGNATURE',''))
        qr=qrcode.make('INSURALIFE-SYNTHETIC|'+fields.get('REPORT_ID','')+'|'+fields.get('ISSUER_ID',''))
        c.drawImage(ImageReader(qr.convert('RGB')),450,515,95,95)
        c.setFillColor(HexColor('#6B7885'));c.setFont('Helvetica',9)
        c.drawString(55,70,'QR is a demo identifier only; source proof is checked against the local issuer ledger.')
    c.setFillColor(HexColor('#BA5E63'));c.setFont('Helvetica-Bold',11)
    c.drawString(52,42,'EDUCATIONAL SIMULATION - NOT VALID FOR MEDICAL OR INSURANCE USE')
    c.save()

verified_baseline={**baseline,'SIGNATURE':signature(baseline)}
verified_event={**event,'SIGNATURE':signature(event)}
generate_pdf('01_verified_baseline.pdf',verified_baseline,title='Consolidated Baseline Health Panel')
generate_pdf('02_verified_heart_event.pdf',verified_event,title='Hospital Discharge and Cardiac Event Summary')
generate_pdf('03_blank_sheet.pdf',blank=True)

# Unknown issuer: some medical-looking fields but no trusted identity/source proof.
unknown={**baseline,'ISSUER_ID':'UNKNOWN-LAB-77','ISSUER_NAME':'Unknown Neighborhood Lab','REPORT_ID':'UNKNOWN-017','SIGNATURE':''}
generate_pdf('04_unregistered_issuer.pdf',unknown,title='Unverified Laboratory Report')
# Manipulated fields no longer match signed canonical issued record or ledger.
tampered={**verified_baseline,'LDL':'244'}
generate_pdf('05_tampered_baseline.pdf',tampered,title='Altered Data After Issuance')
# Word can be a legitimate format, but this mock has no source proof.
d=Document(); d.add_heading('SIMULATED WORD MEDICAL REPORT',0)
d.add_paragraph('UNVERIFIABLE - not from a trusted issuing source')
for k,v in {**baseline,'REPORT_ID':'WORD-CLAIM-999','SIGNATURE':''}.items():
    d.add_paragraph(f'{k}: {v}')
d.add_paragraph('EDUCATIONAL DEMONSTRATION ONLY. Document format alone is not proof of fraud.')
d.save(OUT/'06_word_unverifiable.docx')
(OUT/'WHAT_TO_UPLOAD.txt').write_text('''Demonstration sequence:\n1. Sign in as customer / Demo@123\n2. Upload 01_verified_baseline.pdf with Baseline selected\n3. Upload 02_verified_heart_event.pdf with New health event selected\n4. Submit a claim using the second uploaded report.\n5. Ask the chatbot: Why is my coverage review scheduled?\n6. Test 03_blank_sheet.pdf, 04_unregistered_issuer.pdf, 05_tampered_baseline.pdf and 06_word_unverifiable.docx (no risk update).\n\nALL DOCUMENTS/LABS/PATIENTS ARE SYNTHETIC.\n''',encoding='utf8')
print('Created synthetic reports and issuer ledger in',OUT)
