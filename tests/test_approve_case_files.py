import os
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from cases import cases_bp
from db_instance import db
from models import Case, CaseFile, User


class ApproveCaseFileRetentionTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.upload_root = Path(self.tmpdir.name) / "uploads"
        self.upload_root.mkdir()

        self.app = Flask(__name__)
        self.app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            JWT_SECRET_KEY="test-secret-key-for-approve-case-files",
            UPLOAD_FOLDER=str(self.upload_root),
            SHARED_UPLOAD_ROOT=str(self.upload_root),
        )
        db.init_app(self.app)
        JWTManager(self.app)
        self.app.register_blueprint(cases_bp, url_prefix="/api/cases")

        with self.app.app_context():
            db.create_all()
            admin = User(
                name="系统管理员",
                account="admin",
                email="admin@example.com",
                role="admin",
                department="信息科",
                status="active",
            )
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.flush()

            case = Case(
                id="CASE-APPROVE-FILES",
                title="图片和附件同时脱敏",
                type="traffic",
                type_name="交通事故",
                status="pending",
                uploader_id=admin.id,
                content="待脱敏内容",
            )
            db.session.add(case)
            db.session.flush()

            self.original_doc = self.upload_root / "CASE-APPROVE-FILES" / "case.docx"
            self.original_doc.parent.mkdir(parents=True)
            self.original_doc.write_bytes(b"original document")
            self.desensitized_doc = (
                self.upload_root
                / "_desensitized_attachments"
                / "CASE-APPROVE-FILES"
                / "case_desensitized.docx"
            )
            self.desensitized_doc.parent.mkdir(parents=True)
            self.desensitized_doc.write_bytes(b"desensitized document")

            self.original_image = self.upload_root / "caseimages" / "CASE-APPROVE-FILES" / "car.jpg"
            self.original_image.parent.mkdir(parents=True)
            self.original_image.write_bytes(b"original image")
            self.desensitized_image = self.upload_root / "caseimages" / "CASE-APPROVE-FILES" / "car_desensitized.png"
            self.desensitized_image.write_bytes(b"desensitized image")

            image_file = CaseFile(
                case_id=case.id,
                original_name="car.jpg",
                saved_name="car.jpg",
                file_path=str(self.original_image),
                file_type="JPG",
                file_size=os.path.getsize(self.original_image),
            )
            doc_file = CaseFile(
                case_id=case.id,
                original_name="case.docx",
                saved_name="case.docx",
                file_path=str(self.original_doc),
                file_type="DOCX",
                file_size=os.path.getsize(self.original_doc),
            )
            db.session.add_all([image_file, doc_file])
            db.session.commit()

            self.admin_id = admin.id
            self.image_file_id = image_file.id
            self.doc_file_id = doc_file.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        self.tmpdir.cleanup()

    def test_approve_with_image_results_keeps_desensitized_attachments(self):
        with self.app.app_context():
            token = create_access_token(identity=str(self.admin_id))

        response = self.app.test_client().post(
            "/api/cases/CASE-APPROVE-FILES/approve",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "attachmentResults": [
                    {
                        "fileId": self.doc_file_id,
                        "desensitizedPath": str(self.desensitized_doc),
                    }
                ],
                "imageResults": [
                    {
                        "fileId": self.image_file_id,
                        "originalName": "car_desensitized.png",
                        "desensitizedPath": str(self.desensitized_image),
                    }
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            files = CaseFile.query.filter_by(case_id="CASE-APPROVE-FILES").order_by(CaseFile.original_name).all()
            names = [file.original_name for file in files]
            paths = {file.original_name: file.file_path for file in files}

        self.assertEqual(len(files), 2)
        self.assertIn("case.docx", names)
        self.assertIn("car_desensitized.png", names)
        self.assertEqual(paths["case.docx"], str(self.desensitized_doc))
        self.assertEqual(paths["car_desensitized.png"], str(self.desensitized_image))
        self.assertTrue(self.desensitized_doc.exists())


if __name__ == "__main__":
    unittest.main()
