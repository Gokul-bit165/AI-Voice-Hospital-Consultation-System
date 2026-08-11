import os
from typing import List
from pydantic import BaseModel
from backend.app.core.config import settings
from backend.app.core.prompts import load_prompt_template
from backend.app.services.llm_client import llm_client
from backend.app.schemas.schemas import MedicineSchema, PrescriptionBase

# ReportLab imports
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.graphics.shapes import Drawing
from reportlab.graphics.barcode.qr import QrCodeWidget

class DictatedPrescriptionOutput(BaseModel):
    medicines: List[MedicineSchema] = []

class PrescriptionService:
    def parse_dictation(self, dictation: str) -> List[MedicineSchema]:
        """
        Parses free-form spoken prescription dictation into a structured list of medicines.
        """
        if not dictation or len(dictation.strip()) < 5:
            return []
            
        template = load_prompt_template("prescription_extraction.txt")
        formatted_prompt = template.replace("{dictation}", dictation)
        
        system_instruction = (
            "You are an expert pharmacology transcription system. "
            "Convert prescription dictation into a structured JSON list of medicines. "
            "Strictly transcribe only. Do not invent dosage instructions."
        )
        
        extracted: DictatedPrescriptionOutput = llm_client.extract_structured(
            prompt=formatted_prompt,
            response_model=DictatedPrescriptionOutput,
            system_instruction=system_instruction
        )
        
        return extracted.medicines

    def generate_prescription_pdf(
        self, 
        patient_id: str, 
        visit_id: str, 
        patient_data: dict, 
        doctor_data: dict, 
        medicines: List[dict],
        visit_date: str
    ) -> str:
        """
        Generates an authentic Neha Hospital prescription PDF matching the exact letterhead layout,
        emerald green theme (#1c7a52), doctor credentials, patient details grid, Rx table, signature block, and native QR code.
        """
        patient_folder = os.path.join(settings.STORAGE_DIR, "patients", str(patient_id), "prescriptions")
        os.makedirs(patient_folder, exist_ok=True)
        pdf_filename = f"{visit_id}_prescription.pdf"
        pdf_path = os.path.join(patient_folder, pdf_filename)

        doc = SimpleDocTemplate(
            pdf_path,
            pagesize=A4,
            leftMargin=36,
            rightMargin=36,
            topMargin=36,
            bottomMargin=36
        )

        styles = getSampleStyleSheet()
        green_color = colors.HexColor("#1c7a52")
        ink_color = colors.HexColor("#1b1b1b")

        # Define styles
        hospital_title_style = ParagraphStyle(
            'HospitalTitle',
            parent=styles['Heading1'],
            fontName='Helvetica-Bold',
            fontSize=26,
            leading=30,
            textColor=green_color
        )
        
        doc_name_style = ParagraphStyle(
            'DocName',
            parent=styles['Normal'],
            fontName='Helvetica-Bold',
            fontSize=11,
            leading=14,
            textColor=green_color
        )

        doc_info_style = ParagraphStyle(
            'DocInfo',
            parent=styles['Normal'],
            fontName='Helvetica',
            fontSize=8.5,
            leading=11,
            textColor=ink_color
        )

        body_style = ParagraphStyle(
            'Body',
            parent=styles['Normal'],
            fontName='Helvetica',
            fontSize=9.5,
            leading=13,
            textColor=ink_color
        )
        
        body_bold = ParagraphStyle(
            'BodyBold',
            parent=styles['Normal'],
            fontName='Helvetica-Bold',
            fontSize=9.5,
            leading=13,
            textColor=ink_color
        )

        rx_symbol_style = ParagraphStyle(
            'RxSymbol',
            parent=styles['Normal'],
            fontName='Times-Bold',
            fontSize=28,
            leading=30,
            textColor=green_color
        )

        med_header_style = ParagraphStyle(
            'MedHeader',
            parent=styles['Normal'],
            fontName='Helvetica-Bold',
            fontSize=9.5,
            leading=12,
            textColor=colors.white
        )

        footer_text_style = ParagraphStyle(
            'FooterText',
            parent=styles['Normal'],
            fontName='Helvetica',
            fontSize=8.5,
            leading=11,
            alignment=1, # Center
            textColor=ink_color
        )

        story = []

        # ── 1. Brand Row: Neha Hospital ───────────────────────────────────────
        story.append(Paragraph("<b>Neha Hospital</b>", hospital_title_style))
        story.append(Spacer(1, 4))

        # Brand Underline (300px wide)
        brand_line = Table([[""]], colWidths=[300])
        brand_line.setStyle(TableStyle([
            ('LINEABOVE', (0,0), (-1,-1), 1.5, green_color),
            ('TOPPADDING', (0,0), (-1,-1), 0),
            ('BOTTOMPADDING', (0,0), (-1,-1), 0),
        ]))
        story.append(brand_line)
        story.append(Spacer(1, 8))

        # ── 2. Doctors Row: Left Dr. A. S. Raja | Right Dr. E. Thara Devi ─────
        doc_left = [
            Paragraph("<b>Dr. A. S. Raja</b> <font size=8.5><b>M.S., D.A.,</b></font>", doc_name_style),
            Paragraph("Consultant Surgeon & Anesthesiologist", doc_info_style),
            Paragraph("Reg. No.: 77873", doc_info_style),
            Paragraph("<u>Consulting Time :</u>", doc_info_style),
            Paragraph("9.00 A.M – 2.00 P.M", doc_info_style),
        ]

        doc_right = [
            Paragraph("<b>Dr. E. Thara Devi</b> <font size=8.5><b>D.G.O.,</b></font>", doc_name_style),
            Paragraph("Obstetrician & Gynaecologist", doc_info_style),
            Paragraph("Reg. No.: 73937", doc_info_style),
            Paragraph("<u>Consulting Time :</u>", doc_info_style),
            Paragraph("9.00 A.M – 4.00 P.M", doc_info_style),
        ]

        docs_table = Table([[doc_left, doc_right]], colWidths=[260, 262])
        docs_table.setStyle(TableStyle([
            ('VALIGN', (0,0), (-1,-1), 'TOP'),
            ('ALIGN', (1,0), (1,0), 'RIGHT'),
            ('PADDING', (0,0), (-1,-1), 0),
        ]))
        story.append(docs_table)
        story.append(Spacer(1, 8))

        # Green Header Rule
        header_rule = Table([[""]], colWidths=[522])
        header_rule.setStyle(TableStyle([
            ('LINEBELOW', (0,0), (-1,-1), 2.5, green_color),
            ('TOPPADDING', (0,0), (-1,-1), 0),
            ('BOTTOMPADDING', (0,0), (-1,-1), 0),
        ]))
        story.append(header_rule)
        story.append(Spacer(1, 10))

        # ── 3. Patient Details Grid ───────────────────────────────────────────
        p_name = patient_data.get('full_name', 'N/A')
        p_age = patient_data.get('age', 'N/A')
        p_gender = patient_data.get('gender', 'N/A')
        p_age_sex = f"{p_age} / {p_gender}"
        p_address = patient_data.get('address') or patient_id[:8]
        attending_doc = doctor_data.get('full_name', 'Dr. A. S. Raja')
        reg_no = doctor_data.get('license_number', '77873')

        p_row1 = [
            Paragraph(f"<b>PATIENT NAME:</b> {p_name}", body_style),
            Paragraph(f"<b>AGE / SEX:</b> {p_age_sex}", body_style),
            Paragraph(f"<b>DATE:</b> {visit_date}", body_style),
        ]
        p_row2 = [
            Paragraph(f"<b>ADDRESS / ID:</b> {p_address}", body_style),
            Paragraph(f"<b>ATTENDING DOCTOR:</b> Dr. {attending_doc}", body_style),
            Paragraph(f"<b>REG. NO.:</b> {reg_no}", body_style),
        ]
        p_row3 = [
            Paragraph(f"<b>COMPLAINTS / DIAGNOSIS:</b> {patient_data.get('diagnosis', 'General Consultation')}", body_style),
            "",
            ""
        ]

        patient_grid_data = [
            p_row1,
            p_row2,
            p_row3
        ]

        patient_table = Table(patient_grid_data, colWidths=[240, 160, 122])
        patient_table.setStyle(TableStyle([
            ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
            ('SPAN', (0,2), (2,2)),
            ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F4F8F6")),
            ('BOX', (0,0), (-1,-1), 0.5, green_color),
            ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#D1E7DD")),
            ('PADDING', (0,0), (-1,-1), 6),
        ]))
        story.append(patient_table)
        story.append(Spacer(1, 10))

        # ── 4. Rx Symbol & Medicines Table ───────────────────────────────────
        story.append(Paragraph("<b>℞</b>", rx_symbol_style))
        story.append(Spacer(1, 4))

        med_headers = [
            Paragraph("S.No", med_header_style),
            Paragraph("Medicine Name", med_header_style),
            Paragraph("Strength", med_header_style),
            Paragraph("Frequency", med_header_style),
            Paragraph("Duration", med_header_style),
            Paragraph("Instructions / Warnings", med_header_style),
        ]
        
        med_table_data = [med_headers]
        
        for idx, med in enumerate(medicines, 1):
            name = med.get('name', 'N/A')
            strength = med.get('strength', 'N/A') or 'N/A'
            freq = med.get('frequency', 'N/A') or 'N/A'
            duration = med.get('duration', 'N/A') or 'N/A'
            
            instr = med.get('instructions', '') or ''
            warn = med.get('warnings', '') or ''
            instructions_combined = f"{instr}. {warn}".strip(". ")
            if not instructions_combined:
                instructions_combined = "As directed by physician"

            med_table_data.append([
                Paragraph(str(idx), body_style),
                Paragraph(f"<b>{name}</b>", body_style),
                Paragraph(strength, body_style),
                Paragraph(freq, body_style),
                Paragraph(duration, body_style),
                Paragraph(instructions_combined, body_style),
            ])

        med_table = Table(med_table_data, colWidths=[35, 125, 70, 80, 62, 150])
        med_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), green_color),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#B2D8C6")),
            ('PADDING', (0, 0), (-1, -1), 6),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAF9")]),
        ]))
        story.append(med_table)
        story.append(Spacer(1, 15))

        # ── 5. Bottom Advice & Follow-up ───────────────────────────────────────
        advice_text = patient_data.get('advice', 'Rest well, drink plenty of fluids, and follow dosage schedule strictly.')
        followup_text = patient_data.get('follow_up', 'After 5 days or if symptoms worsen.')

        bottom_data = [
            [
                Paragraph(f"<b>Advice:</b> {advice_text}", body_style),
                Paragraph(f"<b>Follow-up:</b> {followup_text}", body_style)
            ]
        ]
        bottom_table = Table(bottom_data, colWidths=[261, 261])
        bottom_table.setStyle(TableStyle([
            ('VALIGN', (0,0), (-1,-1), 'TOP'),
            ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F4F8F6")),
            ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor("#D1E7DD")),
            ('PADDING', (0,0), (-1,-1), 6),
        ]))
        story.append(bottom_table)
        story.append(Spacer(1, 25))

        # ── 6. Signature Row & QR Code ────────────────────────────────────────
        qr_code = QrCodeWidget(value=str(visit_id))
        qr_code.x = 0
        qr_code.y = 0
        qr_code.barWidth = 60
        qr_code.barHeight = 60
        qr_drawing = Drawing(60, 60)
        qr_drawing.add(qr_code)

        sig_left = [
            Paragraph("<font size=7.5 color='#5c5c5c'>Scan to verify prescription authenticity</font>", body_style),
            Spacer(1, 3),
            qr_drawing
        ]

        sig_right = [
            Spacer(1, 15),
            Table([[""]], colWidths=[150], style=TableStyle([('LINEBELOW', (0,0), (-1,-1), 1, ink_color)])),
            Spacer(1, 4),
            Paragraph("<b>Prescribing Doctor's Signature</b>", body_bold),
            Paragraph(f"Dr. {attending_doc}", doc_info_style),
        ]

        sig_table = Table([[sig_left, sig_right]], colWidths=[260, 262])
        sig_table.setStyle(TableStyle([
            ('VALIGN', (0,0), (-1,-1), 'BOTTOM'),
            ('ALIGN', (1,0), (1,0), 'RIGHT'),
        ]))
        story.append(sig_table)
        story.append(Spacer(1, 15))

        # ── 7. Footer Rule & Address Text ─────────────────────────────────────
        footer_rule = Table([[""]], colWidths=[522])
        footer_rule.setStyle(TableStyle([
            ('LINEBELOW', (0,0), (-1,-1), 2.5, green_color),
            ('TOPPADDING', (0,0), (-1,-1), 0),
            ('BOTTOMPADDING', (0,0), (-1,-1), 0),
        ]))
        story.append(footer_rule)
        story.append(Spacer(1, 6))

        footer_text = "<b>47, South Park Street, Gobichettipalayam – 638452.</b> &nbsp; Contact No.: 04285-221200, 73733 71666."
        story.append(Paragraph(footer_text, footer_text_style))

        # Build PDF
        doc.build(story)
        
        # Return path relative to settings.STORAGE_DIR to save cleanly in the db
        relative_path = os.path.relpath(pdf_path, settings.STORAGE_DIR)
        return relative_path.replace("\\", "/")

prescription_service = PrescriptionService()
