from fastapi.testclient import TestClient

from gurukul_be.main import app

client = TestClient(app)


def test_classroom_catalog() -> None:
    response = client.get("/api/v1/classroom/catalog")

    assert response.status_code == 200
    assert response.json() == {
        "status_code": 200,
        "message": "OK",
        "data": {
            "subject": "Mathematics",
            "teacher_name": "Math Teacher",
        },
    }
