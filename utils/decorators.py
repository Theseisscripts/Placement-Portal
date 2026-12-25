from functools import wraps
from flask import flash, redirect, url_for
from flask_login import current_user
from models import CompanyProfile
from bson import ObjectId


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            flash('Oops! This page is only for administrators.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated_function


def company_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'company':
            flash('This page is only for company representatives.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated_function


def student_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'student':
            flash('This page is only for students.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated_function


def approved_company_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'company':
            flash('Access denied.', 'danger')
            return redirect(url_for('dashboard'))
        
        # MongoDB query instead of SQLAlchemy
        company_doc = CompanyProfile.collection.find_one({'user_id': current_user.id})
        
        if not company_doc or company_doc.get('approval_status') != 'approved':
            flash('Your company account is waiting for admin approval.', 'warning')
            return redirect(url_for('dashboard'))
        
        return f(*args, **kwargs)
    return decorated_function