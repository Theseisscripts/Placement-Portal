from flask import Flask, render_template, redirect, url_for, flash, request, abort, jsonify, send_file, session
from flask_bcrypt import Bcrypt
from flask_login import LoginManager, login_user, current_user, logout_user, login_required
from flask_uploads import UploadSet, configure_uploads, DOCUMENTS
from flask_wtf.csrf import CSRFProtect
from werkzeug.utils import secure_filename
from pymongo import MongoClient
from bson import ObjectId
from datetime import datetime, timedelta
import os
import secrets
import csv
import io
import re
from models import (User, StudentProfile, CompanyProfile, PlacementDrive, 
                    Application, Admin, init_mongo_collections, get_document_by_id,
                    get_user_by_email, get_student_by_user_id, get_company_by_user_id)
from forms import StudentRegistrationForm, CompanyRegistrationForm, LoginForm, PlacementDriveForm, CompanyProfileForm
from utils.decorators import admin_required, company_required, student_required, approved_company_required

app = Flask(__name__)
app.config['SECRET_KEY'] = secrets.token_hex(16)
app.config['UPLOADED_RESUMES_DEST'] = 'static/uploads'
bcrypt = Bcrypt(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'info'
resumes = UploadSet('resumes', DOCUMENTS)
configure_uploads(app, resumes)

# Initialize CSRF protection
csrf = CSRFProtect(app)

# Make CSRF token available in all templates
@app.context_processor
def inject_csrf_token():
    def generate_csrf():
        if 'csrf_token' not in session:
            session['csrf_token'] = secrets.token_hex(32)
        return session['csrf_token']
    return dict(csrf_token=generate_csrf)

# MongoDB Connection
client = MongoClient('mongodb://localhost:27017/')
db = client['placement_portal']

# Initialize collections for models
init_mongo_collections(db)

# Ensure upload directory exists
os.makedirs(app.config['UPLOADED_RESUMES_DEST'], exist_ok=True)


@app.context_processor
def inject_portal_appearance():
    appearance = {
        'portal_theme': 'light',
        'portal_color_scheme': 'default',
        'portal_appearance_saved': False
    }

    try:
        portal_settings = db.portal_settings.find_one({'_id': 'appearance'})
        if portal_settings:
            appearance['portal_theme'] = portal_settings.get('theme', 'light')
            appearance['portal_color_scheme'] = portal_settings.get('color_scheme', 'default')
            appearance['portal_appearance_saved'] = True
        else:
            admin_doc = Admin.collection.find_one(
                {'color_scheme': {'$exists': True}},
                sort=[('appearance_updated_at', -1), ('created_at', -1)]
            )
            if admin_doc:
                appearance['portal_theme'] = admin_doc.get('theme', 'light')
                appearance['portal_color_scheme'] = admin_doc.get('color_scheme', 'default')
                appearance['portal_appearance_saved'] = True
    except Exception:
        pass

    return appearance


@login_manager.user_loader
def load_user(user_id):
    """Load user by ID for Flask-Login"""
    try:
        user_doc = User.collection.find_one({'_id': ObjectId(user_id)})
        if user_doc:
            user = User.from_dict(user_doc)
            user.id = str(user_doc['_id'])  # Ensure ID is set
            return user
    except:
        pass
    return None


def create_admin():
    """Create admin user if not exists"""
    admin_user_doc = User.collection.find_one({'email': 'admin@placement.edu'})
    if not admin_user_doc:
        hashed_password = bcrypt.generate_password_hash('admin123').decode('utf-8')
        user = User(
            email='admin@placement.edu',
            password_hash=hashed_password,
            role='admin',
            is_active=True
        )
        result = User.collection.insert_one(user.to_dict())
        user_id = str(result.inserted_id)
        
        admin = Admin(user_id=user_id, department='Placement Cell')
        Admin.collection.insert_one(admin.to_dict())
        
        print('='*50)
        print('ADMIN CREATED SUCCESSFULLY!')
        print('Email: admin@placement.edu')
        print('Password: admin123')
        print('='*50)


# Call admin creation on startup (similar to before_first_request)
create_admin()


@app.route('/')
def index():
    total_companies = CompanyProfile.collection.count_documents({})
    total_students = StudentProfile.collection.count_documents({})
    total_drives = PlacementDrive.collection.count_documents({'status': 'approved'})
    success_rate = 95
    return render_template('index.html', 
                         total_companies=total_companies,
                         total_students=total_students,
                         total_drives=total_drives,
                         success_rate=success_rate)


@app.route('/register/student', methods=['GET', 'POST'])
def register_student():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    
    form = StudentRegistrationForm()
    
    if form.validate_on_submit():
        try:
            # Check if email already exists
            existing_user = User.collection.find_one({'email': form.email.data})
            if existing_user:
                flash('This email is already registered. Please use a different email or login.', 'error')
                return render_template('auth/register_student.html', form=form)
            
            # Check if roll number already exists
            existing_student = StudentProfile.collection.find_one({'roll_number': form.roll_number.data})
            if existing_student:
                flash(f'Roll number {form.roll_number.data} is already registered. Please verify your roll number or contact administration.', 'error')
                return render_template('auth/register_student.html', form=form)
            
            # Check if contact already exists
            existing_contact = StudentProfile.collection.find_one({'contact': form.contact.data})
            if existing_contact:
                flash('This contact number is already registered. Please use a different number.', 'error')
                return render_template('auth/register_student.html', form=form)
            
            # Create user
            hashed_password = bcrypt.generate_password_hash(form.password.data).decode('utf-8')
            user = User(
                email=form.email.data,
                password_hash=hashed_password,
                role='student',
                is_active=True
            )
            user_result = User.collection.insert_one(user.to_dict())
            user_id = str(user_result.inserted_id)
            
            # Handle resume upload
            resume_filename = None
            if form.resume.data:
                try:
                    if not form.resume.data.filename.endswith('.pdf'):
                        flash('Only PDF files are allowed for resume.', 'error')
                        return render_template('auth/register_student.html', form=form)
                    
                    form.resume.data.seek(0, os.SEEK_END)
                    file_size = form.resume.data.tell()
                    form.resume.data.seek(0)
                    
                    if file_size > 2 * 1024 * 1024:
                        flash('Resume file size must be less than 2MB.', 'error')
                        return render_template('auth/register_student.html', form=form)
                    
                    resume_filename = resumes.save(form.resume.data, name=f"student_{user_id}_")
                except Exception as e:
                    app.logger.error(f"Resume upload error: {str(e)}")
                    flash('Error uploading resume. Please try again.', 'error')
                    return render_template('auth/register_student.html', form=form)
            
            # Create student profile
            student = StudentProfile(
                user_id=user_id,
                full_name=form.full_name.data,
                roll_number=form.roll_number.data,
                course=form.course.data,
                branch=form.branch.data,
                semester=form.semester.data,
                contact=form.contact.data,
                cgpa=form.cgpa.data,
                passing_year=form.passing_year.data,
                resume_path=resume_filename
            )
            StudentProfile.collection.insert_one(student.to_dict())
            
            flash('Congratulations! Registration successful! You can now login.', 'success')
            return redirect(url_for('login'))
            
        except Exception as e:
            app.logger.error(f"Registration error: {str(e)}")
            flash('An unexpected error occurred during registration. Please try again.', 'error')
            return render_template('auth/register_student.html', form=form)
    
    return render_template('auth/register_student.html', form=form)


@app.route('/register/company', methods=['GET', 'POST'])
def register_company():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = CompanyRegistrationForm()
    if form.validate_on_submit():
        # Check if email exists
        existing_user = User.collection.find_one({'email': form.email.data})
        if existing_user:
            flash('This email is already registered. Please use a different email.', 'error')
            return render_template('auth/register_company.html', form=form)
            
        hashed_password = bcrypt.generate_password_hash(form.password.data).decode('utf-8')
        user = User(
            email=form.email.data,
            password_hash=hashed_password,
            role='company',
            is_active=True
        )
        user_result = User.collection.insert_one(user.to_dict())
        user_id = str(user_result.inserted_id)
        
        company = CompanyProfile(
            user_id=user_id,
            company_name=form.company_name.data,
            hr_name=form.hr_name.data,
            hr_email=form.email.data,
            hr_contact=form.hr_contact.data,
            website=form.website.data,
            description=form.description.data,
            approval_status='pending',
            industry='Technology',
            location='Remote'
        )
        CompanyProfile.collection.insert_one(company.to_dict())
        
        flash('Company registration submitted! Please wait for admin approval.', 'info')
        return redirect(url_for('login'))
    return render_template('auth/register_company.html', form=form)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = LoginForm()
    if form.validate_on_submit():
        user_doc = User.collection.find_one({'email': form.email.data})
        if user_doc and bcrypt.check_password_hash(user_doc['password_hash'], form.password.data):
            if not user_doc['is_active']:
                flash('Your account has been deactivated. Please contact admin.', 'danger')
                return redirect(url_for('login'))
            if user_doc['role'] == 'company':
                company_doc = CompanyProfile.collection.find_one({'user_id': str(user_doc['_id'])})
                if company_doc and company_doc.get('approval_status') != 'approved':
                    flash('Your company account is pending admin approval.', 'warning')
                    return redirect(url_for('login'))
            
            user = User.from_dict(user_doc)
            user.id = str(user_doc['_id'])
            login_user(user, remember=True)
            flash(f'Welcome back, {user.email}!', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Login failed. Check email and password.', 'danger')
    return render_template('auth/login.html', form=form)


@app.route('/logout')
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))


@app.route('/dashboard')
@login_required
def dashboard():
    if current_user.role == 'admin':
        return redirect(url_for('admin_dashboard'))
    elif current_user.role == 'company':
        return redirect(url_for('company_dashboard'))
    elif current_user.role == 'student':
        return redirect(url_for('student_dashboard'))
    else:
        return redirect(url_for('index'))


# ==================== ADMIN ROUTES ====================

@app.route('/admin/dashboard')
@login_required
@admin_required
def admin_dashboard():
    total_students = StudentProfile.collection.count_documents({})
    total_companies = CompanyProfile.collection.count_documents({})
    total_drives = PlacementDrive.collection.count_documents({})
    total_applications = Application.collection.count_documents({})
    
    pending_companies = list(CompanyProfile.collection.find({'approval_status': 'pending'}))
    pending_drives = list(PlacementDrive.collection.find({'status': 'pending'}))
    
    approved_companies = CompanyProfile.collection.count_documents({'approval_status': 'approved'})
    approved_drives = PlacementDrive.collection.count_documents({'status': 'approved'})
    
    recent_applications = list(Application.collection.find().sort('application_date', -1).limit(5))
    
    # Convert to model objects for templates
    pending_companies = [CompanyProfile.from_dict(doc) for doc in pending_companies]
    pending_drives = [PlacementDrive.from_dict(doc) for doc in pending_drives]
    recent_applications = [Application.from_dict(doc) for doc in recent_applications]
    
    # Load company data for each drive
    for drive in pending_drives:
        company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(drive.company_id)})
        if company_doc:
            drive.company = CompanyProfile.from_dict(company_doc)
    
    return render_template('admin/dashboard.html',
                         total_students=total_students,
                         total_companies=total_companies,
                         total_drives=total_drives,
                         total_applications=total_applications,
                         pending_companies=pending_companies,
                         pending_drives=pending_drives,
                         approved_companies=approved_companies,
                         approved_drives=approved_drives,
                         recent_applications=recent_applications)


@app.route('/admin/companies')
@login_required
@admin_required
def admin_companies():
    search = request.args.get('search', '')
    status = request.args.get('status', '')
    
    query = {}
    if search:
        query['company_name'] = {'$regex': search, '$options': 'i'}
    
    companies = list(CompanyProfile.collection.find(query))
    
    # Filter by status after query
    if status and status != 'all':
        companies = [c for c in companies if c.get('approval_status') == status]
    
    companies = [CompanyProfile.from_dict(doc) for doc in companies]
    
    return render_template('admin/companies.html', companies=companies, search=search, status=status)


@app.route('/admin/company/<string:company_id>')
@login_required
@admin_required
def admin_view_company(company_id):
    company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(company_id)})
    if not company_doc:
        abort(404)
    company = CompanyProfile.from_dict(company_doc)
    
    drives = list(PlacementDrive.collection.find({'company_id': company_id}).sort('created_at', -1))
    drives = [PlacementDrive.from_dict(doc) for doc in drives]
    
    return render_template('admin/view_company.html', company=company, drives=drives)


@app.route('/admin/company/<string:company_id>/approve')
@login_required
@admin_required
def approve_company(company_id):
    CompanyProfile.collection.update_one(
        {'_id': ObjectId(company_id)},
        {'$set': {'approval_status': 'approved'}}
    )
    company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(company_id)})
    flash(f'Company "{company_doc["company_name"]}" has been approved!', 'success')
    return redirect(request.referrer or url_for('admin_companies'))


@app.route('/admin/company/<string:company_id>/reject')
@login_required
@admin_required
def reject_company(company_id):
    CompanyProfile.collection.update_one(
        {'_id': ObjectId(company_id)},
        {'$set': {'approval_status': 'rejected'}}
    )
    company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(company_id)})
    flash(f'Company "{company_doc["company_name"]}" has been rejected.', 'warning')
    return redirect(request.referrer or url_for('admin_companies'))


@app.route('/admin/company/<string:company_id>/toggle-blacklist')
@login_required
@admin_required
def toggle_company_blacklist(company_id):
    company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(company_id)})
    new_status = not company_doc.get('is_blacklisted', False)
    CompanyProfile.collection.update_one(
        {'_id': ObjectId(company_id)},
        {'$set': {'is_blacklisted': new_status}}
    )
    
    user_id = company_doc['user_id']
    User.collection.update_one(
        {'_id': ObjectId(user_id)},
        {'$set': {'is_active': not company_doc.get('is_blacklisted', False)}}
    )
    
    status = 'blacklisted' if new_status else 'activated'
    flash(f'Company "{company_doc["company_name"]}" has been {status}!', 'success')
    return redirect(request.referrer or url_for('admin_companies'))


@app.route('/admin/company/<string:company_id>/delete')
@login_required
@admin_required
def delete_company(company_id):
    company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(company_id)})
    company_name = company_doc['company_name']
    
    # Delete related drives and applications
    drives = PlacementDrive.collection.find({'company_id': company_id})
    for drive in drives:
        Application.collection.delete_many({'drive_id': str(drive['_id'])})
        PlacementDrive.collection.delete_one({'_id': drive['_id']})
    
    # Delete company and user
    user_id = company_doc['user_id']
    CompanyProfile.collection.delete_one({'_id': ObjectId(company_id)})
    User.collection.delete_one({'_id': ObjectId(user_id)})
    
    flash(f'Company "{company_name}" and all related data have been deleted.', 'success')
    return redirect(url_for('admin_companies'))


@app.route('/admin/drives')
@login_required
@admin_required
def admin_drives():
    drives = list(PlacementDrive.collection.find().sort('created_at', -1))
    
    drives_data = []
    for drive in drives:
        company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(drive['company_id'])})
        drives_data.append({
            'id': str(drive['_id']),
            'job_title': drive['job_title'],
            'company_name': company_doc['company_name'] if company_doc else 'Unknown',
            'company_id': drive['company_id'],
            'package': drive.get('package', ''),
            'location': drive.get('location', ''),
            'min_cgpa': drive.get('min_cgpa', ''),
            'allowed_branches': drive.get('allowed_branches', ''),
            'status': drive.get('status', 'pending'),
            'application_deadline': drive.get('application_deadline', '').strftime('%Y-%m-%d') if drive.get('application_deadline') else '',
            'drive_date': drive.get('drive_date', '').strftime('%Y-%m-%d') if drive.get('drive_date') else '',
            'created_at': drive.get('created_at', datetime.utcnow()).strftime('%Y-%m-%d %H:%M:%S'),
            'job_description': drive.get('job_description', '')[:200]
        })
    
    drives_objects = [PlacementDrive.from_dict(doc) for doc in drives]
    
    # Load company data for each drive object
    for drive in drives_objects:
        company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(drive.company_id)})
        if company_doc:
            drive.company = CompanyProfile.from_dict(company_doc)
    
    return render_template('admin/drives.html', drives=drives_objects, drives_data=drives_data)


@app.route('/admin/drive/<string:drive_id>')
@login_required
@admin_required
def admin_view_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    if not drive_doc:
        abort(404)
    drive = PlacementDrive.from_dict(drive_doc)
    
    applications = list(Application.collection.find({'drive_id': drive_id}))
    for app in applications:
        student_doc = StudentProfile.collection.find_one({'_id': ObjectId(app['student_id'])})
        app['student'] = StudentProfile.from_dict(student_doc) if student_doc else None
    
    return render_template('admin/view_drive.html', drive=drive, applications=applications)


@app.route('/admin/drive/<string:drive_id>/approve')
@login_required
@admin_required
def approve_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    PlacementDrive.collection.update_one(
        {'_id': ObjectId(drive_id)},
        {'$set': {'status': 'approved'}}
    )
    flash(f'Drive "{drive_doc["job_title"]}" has been approved!', 'success')
    return redirect(request.referrer or url_for('admin_drives'))


@app.route('/admin/drive/<string:drive_id>/reject')
@login_required
@admin_required
def reject_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    PlacementDrive.collection.update_one(
        {'_id': ObjectId(drive_id)},
        {'$set': {'status': 'rejected'}}
    )
    flash(f'Drive "{drive_doc["job_title"]}" has been rejected.', 'warning')
    return redirect(request.referrer or url_for('admin_drives'))


@app.route('/admin/drive/<string:drive_id>/close')
@login_required
@admin_required
def admin_close_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    PlacementDrive.collection.update_one(
        {'_id': ObjectId(drive_id)},
        {'$set': {'status': 'closed'}}
    )
    flash(f'Drive "{drive_doc["job_title"]}" has been closed.', 'success')
    return redirect(request.referrer or url_for('admin_drives'))


@app.route('/admin/drive/<string:drive_id>/delete')
@login_required
@admin_required
def admin_delete_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    job_title = drive_doc['job_title']
    Application.collection.delete_many({'drive_id': drive_id})
    PlacementDrive.collection.delete_one({'_id': ObjectId(drive_id)})
    flash(f'Drive "{job_title}" has been deleted.', 'success')
    return redirect(url_for('admin_drives'))


@app.route('/admin/students')
@login_required
@admin_required
def admin_students():
    search = request.args.get('search', '')
    query = {}
    if search:
        query['$or'] = [
            {'full_name': {'$regex': search, '$options': 'i'}},
            {'roll_number': {'$regex': search, '$options': 'i'}},
            {'contact': {'$regex': search, '$options': 'i'}}
        ]
    
    students = list(StudentProfile.collection.find(query))
    students = [StudentProfile.from_dict(doc) for doc in students]
    return render_template('admin/students.html', students=students, search=search)


@app.route('/admin/student/<string:student_id>')
@login_required
@admin_required
def admin_view_student(student_id):
    student_doc = StudentProfile.collection.find_one({'_id': ObjectId(student_id)})
    if not student_doc:
        abort(404)
    student = StudentProfile.from_dict(student_doc)
    
    applications = list(Application.collection.find({'student_id': student_id}))
    for app in applications:
        drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(app['drive_id'])})
        app['drive'] = PlacementDrive.from_dict(drive_doc) if drive_doc else None
    
    return render_template('admin/view_student.html', student=student, applications=applications)


@app.route('/admin/student/<string:student_id>/toggle-status')
@login_required
@admin_required
def toggle_student_status(student_id):
    student_doc = StudentProfile.collection.find_one({'_id': ObjectId(student_id)})
    user_id = student_doc['user_id']
    user_doc = User.collection.find_one({'_id': ObjectId(user_id)})
    
    new_status = not user_doc['is_active']
    User.collection.update_one(
        {'_id': ObjectId(user_id)},
        {'$set': {'is_active': new_status}}
    )
    
    status = 'deactivated' if not new_status else 'activated'
    flash(f'Student "{student_doc["full_name"]}" has been {status}!', 'success')
    return redirect(request.referrer or url_for('admin_students'))


@app.route('/admin/student/<string:student_id>/delete')
@login_required
@admin_required
def delete_student(student_id):
    student_doc = StudentProfile.collection.find_one({'_id': ObjectId(student_id)})
    student_name = student_doc['full_name']
    
    Application.collection.delete_many({'student_id': student_id})
    user_id = student_doc['user_id']
    StudentProfile.collection.delete_one({'_id': ObjectId(student_id)})
    User.collection.delete_one({'_id': ObjectId(user_id)})
    
    flash(f'Student "{student_name}" has been deleted.', 'success')
    return redirect(url_for('admin_students'))


@app.route('/admin/reports')
@login_required
@admin_required
def admin_reports():
    total_students = StudentProfile.collection.count_documents({})
    total_companies = CompanyProfile.collection.count_documents({})
    total_drives = PlacementDrive.collection.count_documents({})
    total_applications = Application.collection.count_documents({})
    
    approved_drives = PlacementDrive.collection.count_documents({'status': 'approved'})
    pending_drives = PlacementDrive.collection.count_documents({'status': 'pending'})
    closed_drives = PlacementDrive.collection.count_documents({'status': 'closed'})
    rejected_drives = PlacementDrive.collection.count_documents({'status': 'rejected'})
    
    applied_apps = Application.collection.count_documents({'status': 'applied'})
    shortlisted_apps = Application.collection.count_documents({'status': 'shortlisted'})
    selected_apps = Application.collection.count_documents({'status': 'selected'})
    rejected_apps = Application.collection.count_documents({'status': 'rejected'})
    
    monthly_apps = []
    for i in range(5, -1, -1):
        date = datetime.now() - timedelta(days=30*i)
        month_str = date.strftime('%Y-%m')
        count = Application.collection.count_documents({
            'application_date': {'$regex': f'^{month_str}', '$options': 'i'}
        })
        monthly_apps.append({
            'month': date.strftime('%b %Y'),
            'count': count
        })
    
    return render_template('admin/reports.html',
                         total_students=total_students,
                         total_companies=total_companies,
                         total_drives=total_drives,
                         total_applications=total_applications,
                         approved_drives=approved_drives,
                         pending_drives=pending_drives,
                         closed_drives=closed_drives,
                         rejected_drives=rejected_drives,
                         applied_apps=applied_apps,
                         shortlisted_apps=shortlisted_apps,
                         selected_apps=selected_apps,
                         rejected_apps=rejected_apps,
                         monthly_apps=monthly_apps)


@app.route('/admin/reports/export')
@login_required
@admin_required
def export_reports():
    output = io.StringIO()
    writer = csv.writer(output)
    
    writer.writerow(['Report Type', 'Metric', 'Value', 'Date'])
    
    writer.writerow(['Students', 'Total', StudentProfile.collection.count_documents({}), datetime.now().strftime('%Y-%m-%d')])
    writer.writerow(['Companies', 'Total', CompanyProfile.collection.count_documents({}), datetime.now().strftime('%Y-%m-%d')])
    writer.writerow(['Drives', 'Total', PlacementDrive.collection.count_documents({}), datetime.now().strftime('%Y-%m-%d')])
    writer.writerow(['Applications', 'Total', Application.collection.count_documents({}), datetime.now().strftime('%Y-%m-%d')])
    
    output.seek(0)
    
    return send_file(
        io.BytesIO(output.getvalue().encode('utf-8')),
        mimetype='text/csv',
        as_attachment=True,
        download_name=f'report_{datetime.now().strftime("%Y%m%d")}.csv'
    )


@app.route('/admin/settings', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_settings():
    admin_doc = Admin.collection.find_one({'user_id': current_user.id})
    if not admin_doc:
        abort(404)
    admin = Admin.from_dict(admin_doc)
    
    if request.method == 'POST':
        Admin.collection.update_one(
            {'user_id': current_user.id},
            {'$set': {'department': request.form.get('department', admin.department)}}
        )
        
        current_pwd = request.form.get('current_password')
        new_pwd = request.form.get('new_password')
        confirm_pwd = request.form.get('confirm_password')
        
        if current_pwd and new_pwd and confirm_pwd:
            user_doc = User.collection.find_one({'_id': ObjectId(current_user.id)})
            if bcrypt.check_password_hash(user_doc['password_hash'], current_pwd):
                if new_pwd == confirm_pwd:
                    new_hash = bcrypt.generate_password_hash(new_pwd).decode('utf-8')
                    User.collection.update_one(
                        {'_id': ObjectId(current_user.id)},
                        {'$set': {'password_hash': new_hash}}
                    )
                    flash('Password updated successfully!', 'success')
                else:
                    flash('New passwords do not match.', 'error')
            else:
                flash('Current password is incorrect.', 'error')
        
        flash('Settings updated successfully!', 'success')
        return redirect(url_for('admin_settings'))
    
    return render_template('admin/settings.html', admin=admin)


# ==================== COMPANY ROUTES ====================

@app.route('/company/dashboard')
@login_required
@company_required
@approved_company_required
def company_dashboard():
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    if not company_doc:
        abort(404)
    company = CompanyProfile.from_dict(company_doc)
    
    drives = list(PlacementDrive.collection.find({'company_id': str(company_doc['_id'])}).sort('created_at', -1))
    
    drive_stats = []
    total_applications = 0
    selected_candidates = 0
    
    for drive_doc in drives:
        app_count = Application.collection.count_documents({'drive_id': str(drive_doc['_id'])})
        selected_count = Application.collection.count_documents({'drive_id': str(drive_doc['_id']), 'status': 'selected'})
        shortlisted_count = Application.collection.count_documents({'drive_id': str(drive_doc['_id']), 'status': 'shortlisted'})
        rejected_count = Application.collection.count_documents({'drive_id': str(drive_doc['_id']), 'status': 'rejected'})
        
        total_applications += app_count
        selected_candidates += selected_count
        
        drive_stats.append({
            'drive': PlacementDrive.from_dict(drive_doc),
            'applications': app_count,
            'selected': selected_count,
            'shortlisted': shortlisted_count,
            'rejected': rejected_count
        })
    
    active_drives = PlacementDrive.collection.count_documents({'company_id': str(company_doc['_id']), 'status': 'approved'})
    
    recent_applications = list(Application.collection.find().sort('application_date', -1).limit(5))
    for app in recent_applications:
        student_doc = StudentProfile.collection.find_one({'_id': ObjectId(app['student_id'])})
        if student_doc:
            app['student'] = StudentProfile.from_dict(student_doc)
    
    active_percentage = (active_drives / len(drives) * 100) if drives else 0
    selection_rate = (selected_candidates / total_applications * 100) if total_applications > 0 else 0
    
    return render_template('company/dashboard.html', 
                         company=company, 
                         drive_stats=drive_stats,
                         total_drives=len(drives),
                         active_drives=active_drives,
                         total_applications=total_applications,
                         selected_candidates=selected_candidates,
                         active_percentage=round(active_percentage),
                         selection_rate=round(selection_rate),
                         recent_applications=recent_applications)


@app.route('/company/create-drive', methods=['GET', 'POST'])
@login_required
@company_required
@approved_company_required
def create_drive():
    form = PlacementDriveForm()
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    company = CompanyProfile.from_dict(company_doc)
    
    if form.validate_on_submit():
        try:
            # Convert and validate data types
            min_cgpa = float(form.min_cgpa.data) if form.min_cgpa.data else 0.0
            package = str(form.package.data).strip()
            allowed_branches = [branch.strip() for branch in form.allowed_branches.data.split(',') if branch.strip()] if form.allowed_branches.data else []
            
            # Convert date objects to datetime for MongoDB compatibility
            application_deadline = None
            drive_date = None
            
            if form.application_deadline.data:
                if hasattr(form.application_deadline.data, 'year'):
                    # Convert datetime.date to datetime.datetime
                    application_deadline = datetime.combine(form.application_deadline.data, datetime.min.time())
                else:
                    application_deadline = form.application_deadline.data
                    
            if form.drive_date.data:
                if hasattr(form.drive_date.data, 'year'):
                    # Convert datetime.date to datetime.datetime
                    drive_date = datetime.combine(form.drive_date.data, datetime.min.time())
                else:
                    drive_date = form.drive_date.data
            
            # Handle additional fields from the template
            max_applications = request.form.get('max_applications')
            skills = request.form.get('skills')
            additional_questions = request.form.get('additional_questions')
            
            drive = PlacementDrive(
                company_id=str(company_doc['_id']),
                job_title=str(form.job_title.data).strip(),
                job_description=str(form.job_description.data).strip(),
                min_cgpa=min_cgpa,
                allowed_branches=allowed_branches,
                package=package,
                location=str(form.location.data).strip(),
                application_deadline=application_deadline,
                drive_date=drive_date,
                status='pending'
            )
            
            # Add additional fields to the drive document
            drive_dict = drive.to_dict()
            if max_applications:
                drive_dict['max_applications'] = int(max_applications)
            if skills:
                drive_dict['skills'] = [skill.strip() for skill in skills.split(',') if skill.strip()]
            if additional_questions:
                drive_dict['additional_questions'] = [q.strip() for q in additional_questions.split('\n') if q.strip()]
            
            PlacementDrive.collection.insert_one(drive_dict)
            
            flash('Placement drive created! Waiting for admin approval.', 'success')
            return redirect(url_for('company_dashboard'))
        except Exception as e:
            app.logger.error(f"Error creating drive: {str(e)}")
            flash('An error occurred while creating the drive. Please try again.', 'error')
            return render_template('company/create_drive.html', form=form, company=company)
    
    return render_template('company/create_drive.html', form=form, company=company)


@app.route('/company/drive/<string:drive_id>')
@login_required
@company_required
def view_drive_applications(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    if not drive_doc:
        abort(404)
    drive = PlacementDrive.from_dict(drive_doc)
    
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    if drive.company_id != str(company_doc['_id']):
        abort(403)
    
    applications = list(Application.collection.find({'drive_id': drive_id}))
    for app in applications:
        student_doc = StudentProfile.collection.find_one({'_id': ObjectId(app['student_id'])})
        if student_doc:
            app['student'] = StudentProfile.from_dict(student_doc)
    
    return render_template('company/drive_applications.html', drive=drive, applications=applications)


@app.route('/drive/<string:drive_id>')
@login_required
def view_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    if not drive_doc:
        abort(404)
    drive = PlacementDrive.from_dict(drive_doc)
    
    student = None
    already_applied = None
    applications = None

    if current_user.role == 'student':
        student_doc = StudentProfile.collection.find_one({'user_id': current_user.id})
        if student_doc:
            student = StudentProfile.from_dict(student_doc)
            already_applied = Application.collection.find_one({
                'student_id': str(student_doc['_id']), 
                'drive_id': drive_id
            })

    if current_user.role in ['company', 'admin']:
        applications = list(Application.collection.find({'drive_id': drive_id}))
        for app in applications:
            student_doc = StudentProfile.collection.find_one({'_id': ObjectId(app['student_id'])})
            if student_doc:
                app['student'] = StudentProfile.from_dict(student_doc)

    return render_template('view_drive.html', drive=drive, student=student, 
                         already_applied=already_applied, applications=applications, now=datetime.today())


@app.route('/company/application/<string:app_id>/status', methods=['POST'])
@login_required
@company_required
def update_application_status(app_id):
    new_status = request.form.get('status')
    Application.collection.update_one(
        {'_id': ObjectId(app_id)},
        {'$set': {'status': new_status, 'updated_at': datetime.utcnow()}}
    )
    flash('Application status updated!', 'success')
    
    app_doc = Application.collection.find_one({'_id': ObjectId(app_id)})
    return redirect(url_for('view_drive_applications', drive_id=app_doc['drive_id']))


@app.route('/company/application/<string:app_id>/shortlist', methods=['POST'])
@login_required
@company_required
def shortlist_application(app_id):
    Application.collection.update_one(
        {'_id': ObjectId(app_id)},
        {'$set': {'status': 'shortlisted', 'updated_at': datetime.utcnow()}}
    )
    flash('Application shortlisted!', 'success')
    return redirect(request.referrer or url_for('company_dashboard'))


@app.route('/company/application/<string:app_id>/select', methods=['POST'])
@login_required
@company_required
def select_application(app_id):
    Application.collection.update_one(
        {'_id': ObjectId(app_id)},
        {'$set': {'status': 'selected', 'updated_at': datetime.utcnow()}}
    )
    flash('Candidate selected!', 'success')
    return redirect(request.referrer or url_for('company_dashboard'))


@app.route('/company/application/<string:app_id>/reject', methods=['POST'])
@login_required
@company_required
def reject_application(app_id):
    Application.collection.update_one(
        {'_id': ObjectId(app_id)},
        {'$set': {'status': 'rejected', 'updated_at': datetime.utcnow()}}
    )
    flash('Application rejected.', 'info')
    return redirect(request.referrer or url_for('company_dashboard'))


@app.route('/company/drive/<string:drive_id>/edit', methods=['GET', 'POST'])
@login_required
@company_required
def edit_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    if not drive_doc:
        abort(404)
    drive = PlacementDrive.from_dict(drive_doc)
    
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    if drive.company_id != str(company_doc['_id']):
        abort(403)
    
    form = PlacementDriveForm(obj=drive)
    
    if form.validate_on_submit():
        PlacementDrive.collection.update_one(
            {'_id': ObjectId(drive_id)},
            {'$set': {
                'job_title': form.job_title.data,
                'job_description': form.job_description.data,
                'min_cgpa': form.min_cgpa.data,
                'allowed_branches': form.allowed_branches.data,
                'package': form.package.data,
                'location': form.location.data,
                'application_deadline': form.application_deadline.data,
                'drive_date': form.drive_date.data,
                'status': 'pending'
            }}
        )
        flash('Drive updated successfully! Waiting for admin re-approval.', 'success')
        return redirect(url_for('company_dashboard'))
    
    return render_template('company/edit_drive.html', form=form, drive=drive)


@app.route('/company/drive/<string:drive_id>/close')
@login_required
@company_required
def close_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    
    if drive_doc['company_id'] != str(company_doc['_id']):
        abort(403)
        
    PlacementDrive.collection.update_one(
        {'_id': ObjectId(drive_id)},
        {'$set': {'status': 'closed'}}
    )
    flash('Drive closed successfully!', 'success')
    return redirect(request.referrer or url_for('company_dashboard'))


@app.route('/company/drive/<string:drive_id>/delete')
@login_required
@company_required
def delete_drive(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    
    if drive_doc['company_id'] != str(company_doc['_id']):
        abort(403)
    
    Application.collection.delete_many({'drive_id': drive_id})
    PlacementDrive.collection.delete_one({'_id': ObjectId(drive_id)})
    
    flash('Drive deleted successfully!', 'success')
    return redirect(url_for('company_dashboard'))


@app.route('/company/drive/<string:drive_id>/duplicate')
@login_required
@company_required
def duplicate_drive(drive_id):
    original_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    
    if original_doc['company_id'] != str(company_doc['_id']):
        abort(403)
    
    new_drive = PlacementDrive(
        company_id=str(company_doc['_id']),
        job_title=f"{original_doc['job_title']} (Copy)",
        job_description=original_doc.get('job_description', ''),
        min_cgpa=original_doc.get('min_cgpa'),
        allowed_branches=original_doc.get('allowed_branches', ''),
        package=original_doc.get('package', ''),
        location=original_doc.get('location', ''),
        application_deadline=original_doc.get('application_deadline'),
        drive_date=original_doc.get('drive_date'),
        status='pending'
    )
    result = PlacementDrive.collection.insert_one(new_drive.to_dict())
    new_drive_id = str(result.inserted_id)
    
    flash('Drive duplicated successfully! Please review and submit.', 'success')
    return redirect(url_for('edit_drive', drive_id=new_drive_id))


@app.route('/company/drive/<string:drive_id>/export')
@login_required
@company_required
def export_applications(drive_id):
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    
    if drive_doc['company_id'] != str(company_doc['_id']):
        abort(403)
    
    applications = list(Application.collection.find({'drive_id': drive_id}))
    
    output = io.StringIO()
    writer = csv.writer(output)
    
    writer.writerow(['Roll Number', 'Student Name', 'Email', 'Course', 'Branch', 'CGPA', 'Applied Date', 'Status'])
    
    for app in applications:
        student_doc = StudentProfile.collection.find_one({'_id': ObjectId(app['student_id'])})
        if student_doc:
            user_doc = User.collection.find_one({'_id': ObjectId(student_doc['user_id'])})
            writer.writerow([
                student_doc.get('roll_number', ''),
                student_doc.get('full_name', ''),
                user_doc.get('email', '') if user_doc else '',
                student_doc.get('course', ''),
                student_doc.get('branch', ''),
                student_doc.get('cgpa', ''),
                app.get('application_date', datetime.utcnow()).strftime('%Y-%m-%d'),
                app.get('status', '')
            ])
    
    output.seek(0)
    
    return send_file(
        io.BytesIO(output.getvalue().encode('utf-8')),
        mimetype='text/csv',
        as_attachment=True,
        download_name=f'applications_{drive_doc["job_title"]}_{datetime.now().strftime("%Y%m%d")}.csv'
    )


@app.route('/company/candidates')
@login_required
@company_required
@approved_company_required
def browse_candidates():
    branch = request.args.get('branch', '')
    min_cgpa = request.args.get('min_cgpa', 0, type=float)
    search = request.args.get('search', '')
    
    query = {}
    if search:
        query['$or'] = [
            {'full_name': {'$regex': search, '$options': 'i'}},
            {'roll_number': {'$regex': search, '$options': 'i'}}
        ]
    if branch:
        query['branch'] = branch
    if min_cgpa:
        query['cgpa'] = {'$gte': min_cgpa}
    
    students = list(StudentProfile.collection.find(query).sort('cgpa', -1))
    students = [StudentProfile.from_dict(doc) for doc in students]
    
    branches = StudentProfile.collection.distinct('branch')
    branches = [b for b in branches if b]
    
    return render_template('company/candidates.html', 
                         students=students, 
                         branches=branches,
                         selected_branch=branch,
                         min_cgpa=min_cgpa,
                         search=search)


@app.route('/company/candidate/<string:student_id>')
@login_required
@company_required
def view_candidate(student_id):
    student_doc = StudentProfile.collection.find_one({'_id': ObjectId(student_id)})
    if not student_doc:
        abort(404)
    student = StudentProfile.from_dict(student_doc)
    return render_template('company/view_candidate.html', student=student)


@app.route('/company/schedule-interview', methods=['POST'])
@login_required
@company_required
def schedule_interview():
    application_id = request.form.get('application_id')
    interview_date = request.form.get('interview_date')
    interview_time = request.form.get('interview_time')
    interview_mode = request.form.get('interview_mode')
    interview_link = request.form.get('interview_link')
    
    flash(f'Interview scheduled for {interview_date} at {interview_time} via {interview_mode}', 'success')
    return redirect(request.referrer or url_for('company_dashboard'))


@app.route('/company/profile', methods=['GET', 'POST'])
@login_required
@company_required
def company_profile():
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    company = CompanyProfile.from_dict(company_doc)
    form = CompanyProfileForm(obj=company)
    
    if form.validate_on_submit():
        update_data = {
            'company_name': form.company_name.data,
            'hr_name': form.hr_name.data,
            'hr_contact': form.hr_contact.data,
            'website': form.website.data,
            'description': form.description.data,
            'industry': form.industry.data,
            'location': form.location.data
        }
        
        if form.logo.data:
            logo_filename = resumes.save(form.logo.data, name=f"company_{company_doc['_id']}_logo")
            update_data['logo'] = logo_filename
        
        CompanyProfile.collection.update_one(
            {'_id': ObjectId(company_doc['_id'])},
            {'$set': update_data}
        )
        
        flash('Profile updated successfully!', 'success')
        return redirect(url_for('company_profile'))
    
    return render_template('company/profile.html', form=form, company=company)


@app.route('/company/settings', methods=['GET', 'POST'])
@login_required
@company_required
def company_settings():
    # Fetch company profile
    company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
    company = CompanyProfile.from_dict(company_doc) if company_doc else None
    
    if request.method == 'POST':
        current_pwd = request.form.get('current_password')
        new_pwd = request.form.get('new_password')
        confirm_pwd = request.form.get('confirm_password')
        
        if current_pwd and new_pwd and confirm_pwd:
            user_doc = User.collection.find_one({'_id': ObjectId(current_user.id)})
            if bcrypt.check_password_hash(user_doc['password_hash'], current_pwd):
                if new_pwd == confirm_pwd:
                    new_hash = bcrypt.generate_password_hash(new_pwd).decode('utf-8')
                    User.collection.update_one(
                        {'_id': ObjectId(current_user.id)},
                        {'$set': {'password_hash': new_hash}}
                    )
                    flash('Password updated successfully!', 'success')
                else:
                    flash('New passwords do not match.', 'error')
            else:
                flash('Current password is incorrect.', 'error')
        
        flash('Settings updated successfully!', 'success')
        return redirect(url_for('company_settings'))
    
    # IMPORTANT: Pass company to the template
    return render_template('company/settings.html', company=company)

# ==================== STUDENT ROUTES ====================

@app.route('/student/dashboard')
@login_required
@student_required
def student_dashboard():
    student_doc = StudentProfile.collection.find_one({'user_id': current_user.id})
    if not student_doc:
        abort(404)
    student = StudentProfile.from_dict(student_doc)
    
    approved_drives = list(PlacementDrive.collection.find({
        'status': 'approved',
        'application_deadline': {'$gte': datetime.today()}
    }).sort('application_deadline', 1))
    
    eligible_drives = []
    upcoming_deadlines = 0
    
    for drive_doc in approved_drives:
        drive = PlacementDrive.from_dict(drive_doc)
        
        if drive.min_cgpa and student.cgpa < drive.min_cgpa:
            continue
        if drive.allowed_branches:
            allowed = [b.strip() for b in drive.allowed_branches.split(',')]
            if student.branch not in allowed:
                continue
        
        already_applied = Application.collection.find_one({
            'student_id': str(student_doc['_id']),
            'drive_id': str(drive_doc['_id'])
        })
        
        if drive.application_deadline <= datetime.today() + timedelta(days=3):
            upcoming_deadlines += 1
            
        eligible_drives.append({
            'drive': drive,
            'can_apply': not already_applied,
            'applied': already_applied is not None
        })
    
    applications = list(Application.collection.find({'student_id': str(student_doc['_id'])}).sort('application_date', -1))
    for app in applications:
        drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(app['drive_id'])})
        if drive_doc:
            app['drive'] = PlacementDrive.from_dict(drive_doc)
    
    total_applications = len(applications)
    shortlisted = sum(1 for app in applications if app.get('status') == 'shortlisted')
    selected = sum(1 for app in applications if app.get('status') == 'selected')
    
    return render_template('student/dashboard.html',
                         student=student,
                         eligible_drives=eligible_drives,
                         applications=applications,
                         total_applications=total_applications,
                         shortlisted=shortlisted,
                         selected=selected,
                         upcoming_deadlines=upcoming_deadlines)


@app.route('/student/drive/<string:drive_id>/apply')
@login_required
@student_required
def apply_drive(drive_id):
    student_doc = StudentProfile.collection.find_one({'user_id': current_user.id})
    drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(drive_id)})
    
    if not drive_doc:
        flash('Drive not found.', 'error')
        return redirect(url_for('student_dashboard'))
    
    existing = Application.collection.find_one({
        'student_id': str(student_doc['_id']),
        'drive_id': drive_id
    })
    
    if existing:
        flash('You have already applied for this drive!', 'warning')
        return redirect(url_for('student_dashboard'))
    
    if drive_doc.get('application_deadline') and drive_doc['application_deadline'] < datetime.today():
        flash('Sorry, the application deadline has passed!', 'danger')
        return redirect(url_for('student_dashboard'))
    
    if drive_doc.get('status') != 'approved':
        flash('This drive is not currently accepting applications.', 'danger')
        return redirect(url_for('student_dashboard'))
    
    application = Application(
        student_id=str(student_doc['_id']),
        drive_id=drive_id,
        status='applied'
    )
    Application.collection.insert_one(application.to_dict())
    
    flash('Successfully applied for the drive! Good luck!', 'success')
    return redirect(url_for('student_dashboard'))


@app.route('/student/profile', methods=['GET', 'POST'])
@login_required
@student_required
def student_profile():
    student_doc = StudentProfile.collection.find_one({'user_id': current_user.id})
    student = StudentProfile.from_dict(student_doc)
    
    # Fetch user data separately to pass to template
    user_doc = User.collection.find_one({'_id': ObjectId(current_user.id)})
    user = User.from_dict(user_doc) if user_doc else None
    
    if request.method == 'POST':
        update_data = {
            'full_name': request.form.get('full_name'),
            'contact': request.form.get('contact'),
            'semester': int(request.form.get('semester')),
            'cgpa': float(request.form.get('cgpa')),
            'passing_year': int(request.form.get('passing_year'))
        }
        
        if 'resume' in request.files:
            file = request.files['resume']
            if file and file.filename:
                if not file.filename.endswith('.pdf'):
                    flash('Only PDF files are allowed for resume.', 'error')
                    return redirect(url_for('student_profile'))
                
                if student.resume_path:
                    old_file = os.path.join(app.config['UPLOADED_RESUMES_DEST'], student.resume_path)
                    if os.path.exists(old_file):
                        os.remove(old_file)
                
                filename = resumes.save(file, name=f"student_{student_doc['_id']}_")
                update_data['resume_path'] = filename
        
        StudentProfile.collection.update_one(
            {'_id': ObjectId(student_doc['_id'])},
            {'$set': update_data}
        )
        
        flash('Profile updated successfully!', 'success')
        return redirect(url_for('student_profile'))
    
    applications = list(Application.collection.find({'student_id': str(student_doc['_id'])}))
    total_apps = len(applications)
    shortlisted = sum(1 for app in applications if app.get('status') == 'shortlisted')
    selected = sum(1 for app in applications if app.get('status') == 'selected')
    
    return render_template('student/profile.html', 
                         student=student,
                         user=user,
                         applications=applications,
                         total_apps=total_apps,
                         shortlisted=shortlisted,
                         selected=selected)

@app.route('/admin/save-appearance', methods=['POST'])
@login_required
@admin_required
def save_appearance():
    data = request.get_json(silent=True) or {}
    theme = data.get('theme', 'light')
    color_scheme = data.get('color_scheme', 'default')
    updated_at = datetime.utcnow()
    
    db.portal_settings.update_one(
        {'_id': 'appearance'},
        {'$set': {
            'theme': theme,
            'color_scheme': color_scheme,
            'updated_by': current_user.id,
            'updated_at': updated_at
        }},
        upsert=True
    )

    Admin.collection.update_one(
        {'user_id': current_user.id},
        {'$set': {
            'theme': theme,
            'color_scheme': color_scheme,
            'appearance_updated_at': updated_at
        }},
        upsert=True
    )
    
    return jsonify({'success': True, 'theme': theme, 'color_scheme': color_scheme})

@app.route('/student/applications')
@login_required
@student_required
def student_applications():
    student_doc = StudentProfile.collection.find_one({'user_id': current_user.id})
    applications = list(Application.collection.find({'student_id': str(student_doc['_id'])}).sort('application_date', -1))
    
    for app in applications:
        drive_doc = PlacementDrive.collection.find_one({'_id': ObjectId(app['drive_id'])})
        if drive_doc:
            app['drive'] = PlacementDrive.from_dict(drive_doc)
    
    return render_template('student/applications.html', applications=applications, student=StudentProfile.from_dict(student_doc))


@app.route('/student/resume/download')
@login_required
@student_required
def download_resume():
    student_doc = StudentProfile.collection.find_one({'user_id': current_user.id})
    if not student_doc:
        flash('Student profile not found.', 'error')
        return redirect(url_for('student_profile'))
    
    student = StudentProfile.from_dict(student_doc)
    
    if not student.resume_path:
        flash('No resume found.', 'error')
        return redirect(url_for('student_profile'))
    
    file_path = os.path.join(app.config['UPLOADED_RESUMES_DEST'], student.resume_path)
    
    if not os.path.exists(file_path):
        flash('Resume file not found.', 'error')
        return redirect(url_for('student_profile'))
    
    return send_file(file_path, as_attachment=True, download_name=f"{student.full_name}_Resume.pdf")


@app.route('/student/resume/delete')
@login_required
@student_required
def delete_resume():
    student_doc = StudentProfile.collection.find_one({'user_id': current_user.id})
    student = StudentProfile.from_dict(student_doc)
    
    if student.resume_path:
        file_path = os.path.join(app.config['UPLOADED_RESUMES_DEST'], student.resume_path)
        if os.path.exists(file_path):
            os.remove(file_path)
        
        StudentProfile.collection.update_one(
            {'_id': ObjectId(student_doc['_id'])},
            {'$set': {'resume_path': None}}
        )
        flash('Resume deleted successfully!', 'success')
    else:
        flash('No resume to delete.', 'info')
    
    return redirect(url_for('student_profile'))


@app.route('/student/settings', methods=['GET', 'POST'])
@login_required
@student_required
def student_settings():
    # Fetch student profile
    student_doc = StudentProfile.collection.find_one({'user_id': current_user.id})
    student = StudentProfile.from_dict(student_doc) if student_doc else None
    
    if request.method == 'POST':
        current_pwd = request.form.get('current_password')
        new_pwd = request.form.get('new_password')
        confirm_pwd = request.form.get('confirm_password')
        
        if current_pwd and new_pwd and confirm_pwd:
            user_doc = User.collection.find_one({'_id': ObjectId(current_user.id)})
            if bcrypt.check_password_hash(user_doc['password_hash'], current_pwd):
                if new_pwd == confirm_pwd:
                    new_hash = bcrypt.generate_password_hash(new_pwd).decode('utf-8')
                    User.collection.update_one(
                        {'_id': ObjectId(current_user.id)},
                        {'$set': {'password_hash': new_hash}}
                    )
                    flash('Password updated successfully!', 'success')
                else:
                    flash('New passwords do not match.', 'error')
            else:
                flash('Current password is incorrect.', 'error')
        
        flash('Settings updated successfully!', 'success')
        return redirect(url_for('student_settings'))
    
    # IMPORTANT: Pass student to the template
    return render_template('student/settings.html', student=student)


# ==================== SHARED ROUTES ====================

@app.route('/notifications')
@login_required
def notifications():
    notifications = []
    return render_template('notifications.html', notifications=notifications)


@app.route('/notifications/mark-read', methods=['POST'])
@login_required
def mark_notifications_read():
    flash('All notifications marked as read.', 'success')
    return redirect(request.referrer or url_for('dashboard'))


@app.route('/search')
@login_required
def search():
    query = request.args.get('q', '').strip()
    selected_filter = request.args.get('filter', 'all')
    sort = request.args.get('sort', 'relevance')
    results = []
    regex = {'$regex': re.escape(query), '$options': 'i'} if query else None

    def format_date(value):
        if isinstance(value, datetime):
            return value.strftime('%b %d, %Y')
        return value or 'N/A'

    def active_student_user(student_doc):
        user_doc = User.collection.find_one({'_id': ObjectId(str(student_doc['user_id']))})
        return user_doc if user_doc and user_doc.get('is_active', True) else None

    def student_result(student_doc):
        user_doc = active_student_user(student_doc)
        if not user_doc:
            return None

        applications_count = Application.collection.count_documents({
            'student_id': str(student_doc['_id'])
        })

        return {
            'type': 'student',
            'id': str(student_doc['_id']),
            'name': student_doc.get('full_name', 'Student'),
            'roll_number': student_doc.get('roll_number', 'N/A'),
            'course': student_doc.get('course') or 'Course N/A',
            'branch': student_doc.get('branch') or 'Branch N/A',
            'semester': student_doc.get('semester') or 'N/A',
            'cgpa': student_doc.get('cgpa') or 'N/A',
            'email': user_doc.get('email', 'N/A'),
            'skills': student_doc.get('skills', []),
            'applications_count': applications_count,
            'url': url_for('admin_view_student', student_id=str(student_doc['_id']))
                   if current_user.role == 'admin'
                   else url_for('view_candidate', student_id=str(student_doc['_id']))
        }

    def company_result(company_doc):
        active_drives = PlacementDrive.collection.count_documents({
            'company_id': str(company_doc['_id']),
            'status': 'approved'
        })
        total_applications = 0
        for drive_doc in PlacementDrive.collection.find({'company_id': str(company_doc['_id'])}, {'_id': 1}):
            total_applications += Application.collection.count_documents({
                'drive_id': str(drive_doc['_id'])
            })

        return {
            'type': 'company',
            'id': str(company_doc['_id']),
            'name': company_doc.get('company_name', 'Company'),
            'industry': company_doc.get('industry', 'Technology'),
            'status': company_doc.get('approval_status', 'pending'),
            'location': company_doc.get('location', 'Remote'),
            'drives_count': active_drives,
            'joined': format_date(company_doc.get('created_at')),
            'description': company_doc.get('description') or 'No description available.',
            'total_applications': total_applications,
            'url': url_for('admin_view_company', company_id=str(company_doc['_id']))
        }

    def drive_result(drive_doc):
        company_doc = CompanyProfile.collection.find_one({'_id': ObjectId(str(drive_doc['company_id']))})
        company_name = company_doc.get('company_name', 'Company') if company_doc else 'Company'

        return {
            'type': 'drive',
            'id': str(drive_doc['_id']),
            'job_title': drive_doc.get('job_title', 'Placement Drive'),
            'company_name': company_name,
            'package': drive_doc.get('package') or 'N/A',
            'location': drive_doc.get('location') or 'N/A',
            'deadline': format_date(drive_doc.get('application_deadline')),
            'min_cgpa': drive_doc.get('min_cgpa') or 'N/A',
            'description': drive_doc.get('job_description') or drive_doc.get('eligibility_criteria') or 'No description available.',
            'branches': [b.strip() for b in (drive_doc.get('allowed_branches') or '').split(',') if b.strip()],
            'url': url_for('admin_view_drive', drive_id=str(drive_doc['_id']))
                   if current_user.role == 'admin'
                   else url_for('view_drive', drive_id=str(drive_doc['_id']))
        }

    def include(result_type):
        return selected_filter in ('', 'all', result_type, f'{result_type}s')
    
    if query and current_user.role == 'student':
        if include('drive'):
            drives = list(PlacementDrive.collection.find({
                'status': 'approved',
                '$or': [
                    {'job_title': regex},
                    {'job_description': regex},
                    {'location': regex},
                    {'allowed_branches': regex}
                ]
            }))
            results.extend(drive_result(doc) for doc in drives)

        if include('company'):
            companies = list(CompanyProfile.collection.find({
                'approval_status': 'approved',
                '$or': [
                    {'company_name': regex},
                    {'industry': regex},
                    {'location': regex},
                    {'description': regex}
                ]
            }))
            results.extend(company_result(doc) for doc in companies)
    
    elif query and current_user.role == 'company':
        if include('student'):
            students = list(StudentProfile.collection.find({
                '$or': [
                    {'full_name': regex},
                    {'roll_number': regex},
                    {'branch': regex},
                    {'course': regex},
                    {'contact': regex}
                ]
            }))
            results.extend(filter(None, (student_result(doc) for doc in students)))

    elif query and current_user.role == 'admin':
        if include('student'):
            students = list(StudentProfile.collection.find({
                '$or': [
                    {'full_name': regex},
                    {'roll_number': regex},
                    {'branch': regex},
                    {'course': regex},
                    {'contact': regex}
                ]
            }))
            results.extend(filter(None, (student_result(doc) for doc in students)))

        if include('company'):
            companies = list(CompanyProfile.collection.find({
                '$or': [
                    {'company_name': regex},
                    {'industry': regex},
                    {'location': regex},
                    {'description': regex}
                ]
            }))
            results.extend(company_result(doc) for doc in companies)

        if include('drive'):
            drives = list(PlacementDrive.collection.find({
                '$or': [
                    {'job_title': regex},
                    {'job_description': regex},
                    {'location': regex},
                    {'allowed_branches': regex}
                ]
            }))
            results.extend(drive_result(doc) for doc in drives)

    results = [result for result in results if result]

    if sort == 'name_asc':
        results.sort(key=lambda item: (item.get('name') or item.get('job_title') or '').lower())
    elif sort == 'name_desc':
        results.sort(key=lambda item: (item.get('name') or item.get('job_title') or '').lower(), reverse=True)
    elif sort == 'newest':
        results.sort(key=lambda item: item.get('joined', ''), reverse=True)
    elif sort == 'oldest':
        results.sort(key=lambda item: item.get('joined', ''))

    return render_template(
        'search_results.html',
        results=results,
        query=query,
        selected_filter=selected_filter,
        sort=sort,
        current_page=1,
        total_results=len(results)
    )


# ==================== ERROR HANDLERS ====================

@app.errorhandler(404)
def not_found_error(error):
    return render_template('errors/404.html'), 404


@app.errorhandler(403)
def forbidden_error(error):
    return render_template('errors/403.html'), 403


@app.errorhandler(500)
def internal_error(error):
    return render_template('errors/500.html'), 500


@app.route('/error/404')
def error_404_preview():
    return render_template('errors/404.html'), 404


@app.route('/error/403')
def error_403_preview():
    return render_template('errors/403.html'), 403


@app.route('/error/500')
def error_500_preview():
    return render_template('errors/500.html'), 500


if __name__ == '__main__':
    app.run(debug=True)
