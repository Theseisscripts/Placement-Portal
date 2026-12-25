# models.py - MongoDB version

from datetime import datetime
from bson import ObjectId

# Helper functions
def json_serializable(data):
    if isinstance(data, dict):
        return {k: json_serializable(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [json_serializable(item) for item in data]
    elif isinstance(data, ObjectId):
        return str(data)
    elif isinstance(data, datetime):
        return data.isoformat()
    else:
        return data


# ==================== USER MODEL ====================
class User:
    collection = None
    
    def __init__(self, email, password_hash, role, is_active=True, created_at=None):
        self.email = email
        self.password_hash = password_hash
        self.role = role
        self.is_active = is_active
        self.created_at = created_at or datetime.utcnow()
        self.id = None  # Will be set when loading from DB
    
    def get_id(self):
        """Return the user ID as a string for Flask-Login"""
        return str(self.id)
    
    def is_authenticated(self):
        return True
    
    def is_active(self):
        return self.is_active
    
    def is_anonymous(self):
        return False
    
    def to_dict(self):
        return {
            'email': self.email,
            'password_hash': self.password_hash,
            'role': self.role,
            'is_active': self.is_active,
            'created_at': self.created_at
        }
    
    @staticmethod
    def from_dict(data):
        user = User(
            email=data['email'],
            password_hash=data['password_hash'],
            role=data['role'],
            is_active=data.get('is_active', True),
            created_at=data.get('created_at', datetime.utcnow())
        )
        if '_id' in data:
            user.id = str(data['_id'])
        return user

# ==================== STUDENT PROFILE MODEL ====================
class StudentProfile:
    collection = None
    
    def __init__(self, user_id, full_name, roll_number, course=None, branch=None,
                 semester=None, contact=None, cgpa=None, passing_year=None, 
                 resume_path=None, created_at=None):
        self.user_id = user_id
        self.full_name = full_name
        self.roll_number = roll_number
        self.course = course
        self.branch = branch
        self.semester = semester
        self.contact = contact
        self.cgpa = cgpa
        self.passing_year = passing_year
        self.resume_path = resume_path
        self.created_at = created_at or datetime.utcnow()
    
    def to_dict(self):
        return {
            'user_id': self.user_id,
            'full_name': self.full_name,
            'roll_number': self.roll_number,
            'course': self.course,
            'branch': self.branch,
            'semester': self.semester,
            'contact': self.contact,
            'cgpa': self.cgpa,
            'passing_year': self.passing_year,
            'resume_path': self.resume_path,
            'created_at': self.created_at
        }
        
    @property
    def user(self):
        """Get the user associated with this student profile"""
        from models import User
        user_doc = User.collection.find_one({'_id': ObjectId(self.user_id)})
        if user_doc:
            return User.from_dict(user_doc)
        return None
    
    @staticmethod
    def from_dict(data):
        student = StudentProfile(
            user_id=data['user_id'],
            full_name=data['full_name'],
            roll_number=data['roll_number'],
            course=data.get('course'),
            branch=data.get('branch'),
            semester=data.get('semester'),
            contact=data.get('contact'),
            cgpa=data.get('cgpa'),
            passing_year=data.get('passing_year'),
            resume_path=data.get('resume_path'),
            created_at=data.get('created_at', datetime.utcnow())
        )
        if '_id' in data:
            student.id = str(data['_id'])
        return student


class CompanyProfile:
    collection = None
    
    def __init__(self, user_id, company_name, hr_name=None, hr_email=None, 
                 hr_contact=None, website=None, description=None, 
                 approval_status='pending', is_blacklisted=False, 
                 industry='Technology', location='Remote', created_at=None):
        self.user_id = user_id
        self.company_name = company_name
        self.hr_name = hr_name
        self.hr_email = hr_email
        self.hr_contact = hr_contact
        self.website = website
        self.description = description
        self.approval_status = approval_status
        self.is_blacklisted = is_blacklisted
        self.industry = industry
        self.location = location
        self.created_at = created_at or datetime.utcnow()
    
    def to_dict(self):
        return {
            'user_id': self.user_id,
            'company_name': self.company_name,
            'hr_name': self.hr_name,
            'hr_email': self.hr_email,
            'hr_contact': self.hr_contact,
            'website': self.website,
            'description': self.description,
            'approval_status': self.approval_status,
            'is_blacklisted': self.is_blacklisted,
            'industry': self.industry,
            'location': self.location,
            'created_at': self.created_at
        }
    
    @staticmethod
    def from_dict(data):
        company = CompanyProfile(
            user_id=data['user_id'],
            company_name=data['company_name'],
            hr_name=data.get('hr_name'),
            hr_email=data.get('hr_email'),
            hr_contact=data.get('hr_contact'),
            website=data.get('website'),
            description=data.get('description'),
            approval_status=data.get('approval_status', 'pending'),
            is_blacklisted=data.get('is_blacklisted', False),
            industry=data.get('industry', 'Technology'),
            location=data.get('location', 'Remote'),
            created_at=data.get('created_at', datetime.utcnow())
        )
        if '_id' in data:
            company.id = str(data['_id'])
        return company


# ==================== PLACEMENT DRIVE MODEL ====================
class PlacementDrive:
    collection = None
    
    def __init__(self, company_id, job_title, job_description=None, 
                 eligibility_criteria=None, min_cgpa=None, allowed_branches=None,
                 package=None, location=None, application_deadline=None, 
                 drive_date=None, status='pending', created_at=None, 
                 max_applications=None, skills=None, additional_questions=None):
        self.company_id = company_id
        self.job_title = job_title
        self.job_description = job_description
        self.eligibility_criteria = eligibility_criteria
        self.min_cgpa = min_cgpa
        self.allowed_branches = allowed_branches
        self.package = package
        self.location = location
        self.application_deadline = application_deadline
        self.drive_date = drive_date
        self.status = status
        self.created_at = created_at or datetime.utcnow()
        self.max_applications = max_applications
        self.skills = skills
        self.additional_questions = additional_questions
    
    def to_dict(self):
        return {
            'company_id': self.company_id,
            'job_title': self.job_title,
            'job_description': self.job_description,
            'eligibility_criteria': self.eligibility_criteria,
            'min_cgpa': self.min_cgpa,
            'allowed_branches': self.allowed_branches,
            'package': self.package,
            'location': self.location,
            'application_deadline': self.application_deadline,
            'drive_date': self.drive_date,
            'status': self.status,
            'created_at': self.created_at,
            'max_applications': self.max_applications,
            'skills': self.skills,
            'additional_questions': self.additional_questions
        }
    
    @staticmethod
    def from_dict(data):
        drive = PlacementDrive(
            company_id=data['company_id'],
            job_title=data['job_title'],
            job_description=data.get('job_description'),
            eligibility_criteria=data.get('eligibility_criteria'),
            min_cgpa=data.get('min_cgpa'),
            allowed_branches=data.get('allowed_branches'),
            package=data.get('package'),
            location=data.get('location'),
            application_deadline=data.get('application_deadline'),
            drive_date=data.get('drive_date'),
            status=data.get('status', 'pending'),
            created_at=data.get('created_at', datetime.utcnow()),
            max_applications=data.get('max_applications'),
            skills=data.get('skills'),
            additional_questions=data.get('additional_questions')
        )
        if '_id' in data:
            drive.id = str(data['_id'])
        return drive


# ==================== APPLICATION MODEL ====================
class Application:
    collection = None
    
    def __init__(self, student_id, drive_id, status='applied', remarks=None, 
                 application_date=None, updated_at=None):
        self.student_id = student_id
        self.drive_id = drive_id
        self.status = status
        self.remarks = remarks
        self.application_date = application_date or datetime.utcnow()
        self.updated_at = updated_at or datetime.utcnow()
    
    def to_dict(self):
        return {
            'student_id': self.student_id,
            'drive_id': self.drive_id,
            'status': self.status,
            'remarks': self.remarks,
            'application_date': self.application_date,
            'updated_at': self.updated_at
        }
    
    @staticmethod
    def from_dict(data):
        application = Application(
            student_id=data['student_id'],
            drive_id=data['drive_id'],
            status=data.get('status', 'applied'),
            remarks=data.get('remarks'),
            application_date=data.get('application_date', datetime.utcnow()),
            updated_at=data.get('updated_at', datetime.utcnow())
        )
        if '_id' in data:
            application.id = str(data['_id'])
        return application


# ==================== ADMIN MODEL ====================
class Admin:
    collection = None
    
    def __init__(self, user_id, department='Placement Cell', created_at=None):
        self.user_id = user_id
        self.department = department
        self.created_at = created_at or datetime.utcnow()
    
    def to_dict(self):
        return {
            'user_id': self.user_id,
            'department': self.department,
            'created_at': self.created_at
        }
    
    @staticmethod
    def from_dict(data):
        admin = Admin(
            user_id=data['user_id'],
            department=data.get('department', 'Placement Cell'),
            created_at=data.get('created_at', datetime.utcnow())
        )
        if '_id' in data:
            admin.id = str(data['_id'])
        return admin


# ==================== INITIALIZATION FUNCTION ====================
def init_mongo_collections(db):
    """Initialize all collections and create indexes"""
    
    # Set collection references for all models
    User.collection = db['users']
    StudentProfile.collection = db['students']
    CompanyProfile.collection = db['companies']
    PlacementDrive.collection = db['drives']
    Application.collection = db['applications']
    Admin.collection = db['admins']
    
    # Create indexes for better performance
    db.users.create_index('email', unique=True)
    db.users.create_index('role')
    
    db.students.create_index('user_id', unique=True)
    db.students.create_index('roll_number', unique=True)
    db.students.create_index('branch')
    db.students.create_index('cgpa')
    
    db.companies.create_index('user_id', unique=True)
    db.companies.create_index('company_name')
    db.companies.create_index('approval_status')
    
    db.drives.create_index('company_id')
    db.drives.create_index('status')
    db.drives.create_index('application_deadline')
    db.drives.create_index('min_cgpa')
    
    db.applications.create_index([('student_id', 1), ('drive_id', 1)], unique=True)
    db.applications.create_index('status')
    db.applications.create_index('application_date')
    
    db.admins.create_index('user_id', unique=True)
    
    print("✅ MongoDB collections initialized with indexes")


# ==================== HELPER FUNCTIONS ====================
def get_document_by_id(collection, doc_id):
    """Get document by string ID (converts to ObjectId)"""
    try:
        return collection.find_one({'_id': ObjectId(doc_id)})
    except:
        return None


def get_user_by_email(email):
    """Get user by email"""
    return User.collection.find_one({'email': email})


def get_student_by_user_id(user_id):
    """Get student profile by user_id"""
    return StudentProfile.collection.find_one({'user_id': user_id})


def get_company_by_user_id(user_id):
    """Get company profile by user_id"""
    return CompanyProfile.collection.find_one({'user_id': user_id})


def get_admin_by_user_id(user_id):
    """Get admin profile by user_id"""
    return Admin.collection.find_one({'user_id': user_id})