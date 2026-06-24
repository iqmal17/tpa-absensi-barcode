import os
import json
import qrcode
from datetime import datetime, timedelta
from io import BytesIO
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_file, send_from_directory
from flask_sqlalchemy import SQLAlchemy
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'tpa-absensi-barcode-2024')

base_dir = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(base_dir, 'data.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

QR_FOLDER = os.path.join(base_dir, 'static', 'qrcodes')
os.makedirs(QR_FOLDER, exist_ok=True)

db = SQLAlchemy(app)

HARI = ['SENIN', 'SELASA', 'RABU', 'KAMIS', 'JUMAT', 'SABTU', 'AHAD']


class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    gender = db.Column(db.String(20), nullable=False)
    barcode = db.Column(db.String(50), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class Attendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False)
    date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(5), default='H')
    created_at = db.Column(db.DateTime, default=datetime.now)


with app.app_context():
    db.create_all()


def generate_barcode(student_id):
    """Generate QR code berisi ID santri."""
    code = f"TPA-{student_id:04d}"
    qr = qrcode.QRCode(version=1, box_size=10, border=2)
    qr.add_data(code)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    filename = f"qr_{student_id}.png"
    filepath = os.path.join(QR_FOLDER, filename)
    img.save(filepath)
    return code, filename


def get_monday(date):
    return date - timedelta(days=date.weekday())


def get_week_dates(monday):
    return [monday + timedelta(days=i) for i in range(7)]


@app.route('/')
def index():
    date_str = request.args.get('date', '')
    try:
        selected_date = datetime.strptime(date_str, '%Y-%m-%d').date() if date_str else datetime.now().date()
    except ValueError:
        selected_date = datetime.now().date()

    monday = get_monday(selected_date)
    week_dates = get_week_dates(monday)
    students = Student.query.order_by(Student.id).all()

    data = []
    for student in students:
        row = {'student': student, 'days': []}
        for day in week_dates:
            att = Attendance.query.filter_by(student_id=student.id, date=day).first()
            row['days'].append({'date': day, 'status': att.status if att else ''})
        data.append(row)

    prev_week = (monday - timedelta(days=7)).strftime('%Y-%m-%d')
    next_week = (monday + timedelta(days=7)).strftime('%Y-%m-%d')
    week_info = list(zip(HARI, week_dates))

    return render_template('index.html', data=data, week_dates=week_dates, monday=monday,
                           selected_date=selected_date, week_info=week_info,
                           prev_week=prev_week, next_week=next_week, hari=HARI)


@app.route('/scan')
def scan():
    return render_template('scan.html')


@app.route('/register')
def register():
    return render_template('register.html')


@app.route('/students')
def students():
    all_students = Student.query.order_by(Student.id).all()
    return render_template('students.html', students=all_students)


@app.route('/print-cards')
def print_cards():
    all_students = Student.query.order_by(Student.id).all()
    return render_template('print_cards.html', students=all_students)


@app.route('/api/register', methods=['POST'])
def api_register():
    try:
        data = request.get_json()
        name = data.get('name', '').strip().upper()
        gender = data.get('gender', '').strip().upper()

        if not name or not gender:
            return jsonify({'success': False, 'message': 'Nama dan jenis kelamin harus diisi'}), 400

        existing = Student.query.filter_by(name=name).first()
        if existing:
            return jsonify({'success': False, 'message': f'Nama {name} sudah ada'}), 400

        student = Student(name=name, gender=gender, barcode='TEMP')
        db.session.add(student)
        db.session.commit()

        barcode, filename = generate_barcode(student.id)
        student.barcode = barcode
        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Santri berhasil didaftarkan',
            'student_id': student.id,
            'barcode': barcode,
            'qr_url': f"/static/qrcodes/{filename}"
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/scan', methods=['POST'])
def api_scan():
    try:
        data = request.get_json()
        barcode = data.get('barcode', '').strip().upper()
        date_str = data.get('date', datetime.now().strftime('%Y-%m-%d'))

        if not barcode:
            return jsonify({'success': False, 'message': 'Barcode tidak terbaca'}), 400

        student = Student.query.filter_by(barcode=barcode).first()
        if not student:
            return jsonify({'success': False, 'message': 'Barcode tidak ditemukan'}), 404

        try:
            date_obj = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            date_obj = datetime.now().date()

        # Hapus absensi lama di tanggal yang sama jika ada
        Attendance.query.filter_by(student_id=student.id, date=date_obj).delete()

        att = Attendance(student_id=student.id, date=date_obj, status='H')
        db.session.add(att)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': f'{student.name} berhasil absen',
            'student': {
                'id': student.id,
                'name': student.name,
                'gender': student.gender,
                'barcode': student.barcode
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/students')
def api_students():
    students = Student.query.order_by(Student.id).all()
    return jsonify({
        'success': True,
        'students': [{'id': s.id, 'name': s.name, 'gender': s.gender, 'barcode': s.barcode} for s in students]
    })


@app.route('/delete_student/<int:id>', methods=['POST'])
def delete_student(id):
    student = Student.query.get_or_404(id)
    # Hapus file QR
    qr_path = os.path.join(QR_FOLDER, f"qr_{student.id}.png")
    if os.path.exists(qr_path):
        os.remove(qr_path)
    db.session.delete(student)
    db.session.commit()
    flash('Data santri berhasil dihapus.', 'success')
    return redirect(url_for('students'))


@app.route('/download_excel')
def download_excel():
    date_str = request.args.get('date', '')
    try:
        selected_date = datetime.strptime(date_str, '%Y-%m-%d').date() if date_str else datetime.now().date()
    except ValueError:
        selected_date = datetime.now().date()

    monday = get_monday(selected_date)
    week_dates = get_week_dates(monday)
    students = Student.query.order_by(Student.id).all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Absensi TPA"

    ws.merge_cells('A1:J1')
    ws['A1'] = "ABSENSI TPA - BARCODE"
    ws['A1'].font = Font(bold=True, size=14)
    ws['A1'].alignment = Alignment(horizontal='center')

    ws.merge_cells('A2:J2')
    ws['A2'] = f"Minggu: {monday.strftime('%d %B %Y')} - {week_dates[-1].strftime('%d %B %Y')}"
    ws['A2'].alignment = Alignment(horizontal='center')

    headers = ['NO', 'NAMA SANTRI', 'JENIS KELAMIN'] + \
              [f"{hari}\n{date.strftime('%d/%m')}" for hari, date in zip(HARI, week_dates)]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=4, column=col, value=header)
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill(start_color='009A4B', end_color='009A4B', fill_type='solid')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    thin_border = Border(left=Side(style='thin'), right=Side(style='thin'),
                         top=Side(style='thin'), bottom=Side(style='thin'))

    for i, student in enumerate(students, 1):
        ws.cell(row=4+i, column=1, value=i).alignment = Alignment(horizontal='center')
        ws.cell(row=4+i, column=2, value=student.name)
        ws.cell(row=4+i, column=3, value=student.gender).alignment = Alignment(horizontal='center')

        for j, day in enumerate(week_dates, 4):
            att = Attendance.query.filter_by(student_id=student.id, date=day).first()
            cell = ws.cell(row=4+i, column=j, value=att.status if att else '')
            cell.alignment = Alignment(horizontal='center')

        for j in range(1, 11):
            ws.cell(row=4+i, column=j).border = thin_border

    ws.column_dimensions['A'].width = 5
    ws.column_dimensions['B'].width = 35
    ws.column_dimensions['C'].width = 18
    for j in range(4, 11):
        ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = 12

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"absensi_tpa_barcode_{monday.strftime('%Y%m%d')}.xlsx"
    return send_file(output, as_attachment=True, download_name=filename,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


application = app

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=True)
