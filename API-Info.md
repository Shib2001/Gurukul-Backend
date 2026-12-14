# API Info

This document records the backend API contract. Add future API groups as new
sections in this file.

## Authentication API

### Overview

- **Base URL (local):** `http://127.0.0.1:8000`
- **Base path:** `/api/v1/auth`
- **Content type:** `application/json`
- **Path parameters:** None for the current auth endpoints.
- **Query parameters:** None for the current auth endpoints.
- **Auth module:** `src/gurukul_be/api/v1/auth.py`
- **Request and response schemas:** `src/gurukul_be/schemas/auth.py`
- **Business logic:** `src/gurukul_be/services/auth.py` and
  `src/gurukul_be/services/password_reset.py`
- **Database models:** `src/gurukul_be/models/identity.py`
- **Email delivery:** `src/gurukul_be/integrations/email.py`

The API router is mounted under `/api/v1` by `src/gurukul_be/main.py`. Successful
responses use this common envelope:

```json
{
  "status_code": 200,
  "message": "OK",
  "data": {}
}
```

Errors use this shape:

```json
{
  "status_code": 422,
  "message": "Unprocessable Entity",
  "detail": "Request validation failed",
  "errors": [
    {
      "field": "password",
      "message": "String should have at least 8 characters",
      "code": "string_too_short"
    }
  ]
}
```

Validation errors return HTTP `422`. Other documented error codes are listed
with the endpoints below. The error envelope is implemented in
`src/gurukul_be/main.py`.

### Shared response shapes

#### Student

```json
{
  "id": "UUID",
  "roll_number": "GUR-26-000042",
  "display_name": "A Student",
  "email": "student@example.com",
  "date_of_birth": "2010-05-12",
  "grade_level": "10",
  "phone_number": "+919876543210",
  "liked_subjects": ["Mathematics", "Science"]
}
```

`date_of_birth`, `grade_level`, and `phone_number` can be `null`. The student
response never includes a password or password hash.

#### Authentication data

```json
{
  "access_token": "<short-lived JWT>",
  "refresh_token": "<opaque refresh token>",
  "token_type": "bearer",
  "student": {}
}
```

Use the access token on protected endpoints as:

```text
Authorization: Bearer <access_token>
```

Access tokens last 30 minutes. Refresh tokens last 30 days and are rotated when
used. The current response does not include token-expiration fields.

### Endpoints

#### 1. Register

- **Method and path:** `POST /api/v1/auth/register`
- **Purpose:** Create a pending student account and profile, assign a roll
  number, save a password hash, and start email verification.
- **API module:** `api/v1/auth.py` (`register`)
- **Service:** `services/auth.py` (`register_student`)
- **Request body:**

```json
{
  "display_name": "A Student",
  "date_of_birth": "2010-05-12",
  "grade_level": 10,
  "liked_subjects": ["Mathematics", "Science"],
  "phone_number": "+91 9876543210",
  "email": "student@example.com",
  "password": "<password, 8 to 128 characters>"
}
```

- `display_name`: required, 1-120 characters; repeated whitespace is collapsed.
- `date_of_birth`: required ISO date and must be in the past.
- `grade_level`: required integer from 1 through 10.
- `liked_subjects`: required list of 1-20 unique subjects; each subject must
  contain 1-50 characters.
- `phone_number`: required; 7-15 digits, optionally prefixed with `+`;
  spaces and other formatting characters are removed.
- `email`: required valid email address.
- `password`: required, 8-128 characters; it is hashed before storage.
- **Path/query parameters:** None.
- **Success:** HTTP `202 Accepted`.
- **Response data:**

```json
{
  "message": "Registration submitted. Check your email for the verification code.",
  "email": "student@example.com",
  "roll_number": "GUR-26-000042"
}
```

In development, if `EMAIL_VERIFICATION_RETURN_CODE_IN_RESPONSE=true`, the
response also includes `verification_code`. Otherwise the code is sent by
email. The code expires after 10 minutes. A duplicate email returns `409
Conflict`. If email delivery is required but not configured, registration
returns `503 Service Unavailable`.

#### 2. Verify email

- **Method and path:** `POST /api/v1/auth/verify-email`
- **Purpose:** Activate a pending student account and return authentication
  tokens.
- **API module:** `api/v1/auth.py` (`verify_email`)
- **Service:** `services/auth.py` (`verify_student_email`)
- **Request body:**

```json
{
  "identifier": "student@example.com",
  "code": "123456"
}
```

- `identifier`: required email address or student roll number.
- `code`: required six-digit verification code.
- **Path/query parameters:** None.
- **Success:** HTTP `200 OK`; response data is the shared Authentication data.
- **Errors:** `400 Bad Request` for an invalid, expired, used, or locked code.
  A code expires after 10 minutes and allows at most five failed attempts.

#### 3. Resend email verification code

- **Method and path:** `POST /api/v1/auth/verify-email/resend`
- **Purpose:** Request another verification code for a pending account.
- **API module:** `api/v1/auth.py` (`resend_verification_email`)
- **Service:** `services/auth.py` (`resend_email_verification_code`)
- **Request body:**

```json
{
  "identifier": "student@example.com"
}
```

- `identifier`: required email address or student roll number.
- **Path/query parameters:** None.
- **Success:** HTTP `202 Accepted` with a generic message. A code is included
  only when development code-return mode is enabled.
- **Limits:** At least 60 seconds between sends; at most three requests per
  hour. The generic response avoids revealing whether an account exists.
- **Error:** `503 Service Unavailable` if email delivery is required but not
  configured.

#### 4. Login

- **Method and path:** `POST /api/v1/auth/login`
- **Purpose:** Authenticate an active student and return access and refresh
  tokens.
- **API module:** `api/v1/auth.py` (`login`)
- **Service:** `services/auth.py` (`login_student`)
- **Request body:**

```json
{
  "identifier": "student@example.com",
  "password": "<password>"
}
```

- `identifier`: required email, student roll number, or display name.
- `password`: required, 1-128 characters.
- **Path/query parameters:** None.
- **Success:** HTTP `200 OK`; response data is the shared Authentication data.
- **Errors:** `401 Unauthorized` for invalid credentials or an ambiguous
  display name. `403 Forbidden` when the account still needs email
  verification.

#### 5. Refresh tokens

- **Method and path:** `POST /api/v1/auth/refresh`
- **Purpose:** Exchange a valid refresh token for a new access token and a
  rotated refresh token.
- **API module:** `api/v1/auth.py` (`refresh`)
- **Service:** `services/auth.py` (`refresh_student_tokens`)
- **Request body:**

```json
{
  "refresh_token": "<refresh token>"
}
```

- `refresh_token`: required, 32-128 characters.
- **Path/query parameters:** None.
- **Success:** HTTP `200 OK`; response data is the shared Authentication data.
- **Error:** `401 Unauthorized` for an invalid, expired, revoked, or previously
  used refresh token. Refresh-token reuse revokes the user's active sessions.

#### 6. Logout

- **Method and path:** `POST /api/v1/auth/logout`
- **Purpose:** Revoke the submitted refresh token. The current access token
  remains valid until it expires.
- **API module:** `api/v1/auth.py` (`logout`)
- **Service:** `services/auth.py` (`logout_student`)
- **Request body:**

```json
{
  "refresh_token": "<refresh token>"
}
```

- `refresh_token`: required, 32-128 characters.
- **Path/query parameters:** None.
- **Success:** HTTP `200 OK`.

```json
{
  "message": "You have been signed out."
}
```

#### 7. Get current student

- **Method and path:** `GET /api/v1/auth/me`
- **Purpose:** Return the student associated with the access token.
- **API module:** `api/v1/auth.py` (`get_me`)
- **Service:** `services/auth.py` (`get_student_by_id`, `_student_response`)
- **Request body:** None.
- **Path/query parameters:** None.
- **Required header:** `Authorization: Bearer <access_token>`.
- **Success:** HTTP `200 OK`; response data is the shared Student object.
- **Error:** `401 Unauthorized` if the access token is missing, invalid,
  expired, revoked, or belongs to an inactive account.

#### 8. Update current student profile

- **Method and path:** `PATCH /api/v1/auth/me`
- **Purpose:** Update one or more profile fields for the authenticated student.
- **API module:** `api/v1/auth.py` (`update_me`)
- **Schema:** `schemas/auth.py` (`UpdateProfileRequest`)
- **Service:** `services/auth.py` (`update_student_profile`)
- **Required header:** `Authorization: Bearer <access_token>`.
- **Request body:** At least one of the following fields is required. Unknown
  fields are rejected.

```json
{
  "display_name": "A Student",
  "date_of_birth": "2010-05-12",
  "grade_level": 10,
  "liked_subjects": ["Mathematics", "Science"],
  "phone_number": "+91 9876543210"
}
```

- `display_name`: optional, 1-120 characters.
- `date_of_birth`: optional ISO date in the past.
- `grade_level`: optional integer from 1 through 10.
- `liked_subjects`: optional list of 1-20 unique subjects, each 1-50 characters.
- `phone_number`: optional number with 7-15 digits after formatting is removed.
- **Path/query parameters:** None.
- **Success:** HTTP `200 OK`; response data is the updated Student object.
- **Error:** `401 Unauthorized` for invalid access token; `422 Unprocessable
Entity` for an empty or invalid update.

#### 9. Request password reset

- **Method and path:** `POST /api/v1/auth/password-reset/request`
- **Purpose:** Start password recovery by sending a one-time code to the
  registered email address.
- **API module:** `api/v1/auth.py` (`request_password_reset`)
- **Service:** `services/password_reset.py`
- **Request body:**

```json
{
  "identifier": "student@example.com"
}
```

- `identifier`: required email address or student roll number.
- **Path/query parameters:** None.
- **Success:** HTTP `202 Accepted` with a generic message, whether or not the
  account exists. In development, if `PASSWORD_RESET_RETURN_CODE_IN_RESPONSE=true`,
  the response also includes `otp_code` instead of sending email.
- **Limits:** Code expires after 10 minutes; at least 60 seconds between
  requests; at most three requests per hour.
- **Error:** `503 Service Unavailable` if email delivery is required but not
  configured.

#### 10. Verify password-reset code

- **Method and path:** `POST /api/v1/auth/password-reset/verify`
- **Purpose:** Check the one-time code and issue a short-lived reset token.
- **API module:** `api/v1/auth.py` (`verify_password_reset`)
- **Service:** `services/password_reset.py`
- **Request body:**

```json
{
  "identifier": "student@example.com",
  "code": "123456"
}
```

- `identifier`: required email address or student roll number.
- `code`: required six-digit code.
- **Path/query parameters:** None.
- **Success:** HTTP `200 OK`.

```json
{
  "reset_token": "<short-lived reset token>",
  "expires_in_seconds": 900
}
```

- **Error:** `400 Bad Request` for an invalid, expired, consumed, or locked
  code. At most five incorrect attempts are allowed.

#### 11. Confirm password reset

- **Method and path:** `POST /api/v1/auth/password-reset/confirm`
- **Purpose:** Set a new password using the reset token. Existing access tokens
  are invalidated.
- **API module:** `api/v1/auth.py` (`confirm_password_reset`)
- **Service:** `services/password_reset.py` (`reset_student_password`)
- **Request body:**

```json
{
  "reset_token": "<reset token from the verify step>",
  "new_password": "<new password, 8 to 128 characters>"
}
```

- `reset_token`: required, 32-128 characters; expires 15 minutes after code
  verification.
- `new_password`: required, 8-128 characters.
- **Path/query parameters:** None.
- **Success:** HTTP `200 OK`.

```json
{
  "message": "Your password has been reset. Please sign in with your new password."
}
```

- **Error:** `400 Bad Request` for an invalid, expired, or already-used token.

### Auth flow summaries

#### New account

1. `POST /register` creates a pending account and sends or returns a verification
   code, depending on configuration.
2. `POST /verify-email` verifies the code and returns authentication tokens.
3. Use the access token as a Bearer token for `/me` endpoints.

#### Returning account

1. `POST /login` returns access and refresh tokens.
2. When the access token expires, `POST /refresh` exchanges the refresh token
   for new tokens.
3. `POST /logout` revokes the refresh token.

#### Forgot password

1. `POST /password-reset/request` requests a one-time code.
2. `POST /password-reset/verify` exchanges the code for a reset token.
3. `POST /password-reset/confirm` uses that token to set a new password.

### Notes

- Passwords are hashed before being stored. Never send or store a plain-text
  password in a response.
- Verification and reset codes are stored as hashes, expire, and have attempt
  and resend limits.
- Development-only code-return settings must remain disabled in production.
- Configure SMTP settings for email delivery. Do not put SMTP credentials or
  session secrets in this document.
- The authentication route definitions and schemas are the source of truth;
  update this document when their contract changes.

## Classroom Voice API

Classroom voice output is generated on demand for a saved teacher message.
Speech-to-text is performed by the frontend browser; there is no backend
transcription endpoint. The OpenRouter key and TTS provider configuration stay
in Gurukul-AI and must never be sent to the frontend.

### Student voice input

1. The frontend uses browser speech recognition to convert the student's speech
   to text. Browser support and recognition behavior vary by browser.
2. The frontend may show the transcript for correction, then sends it using the
   existing `POST /api/v1/classroom/sessions/{session_id}/messages` request.
3. The normal response contains the teacher message `id` and text `content`.

### Play a teacher response

- **Method and path:** `POST
  /api/v1/classroom/sessions/{session_id}/messages/{message_id}/audio`
- **Purpose:** Generate MP3 speech for a completed teacher response already
  saved in the student's classroom session.
- **Authentication:** Student Bearer access token. The session must belong to
  the student, and the message must be a completed teacher message in that
  session.
- **Request body:** None.
- **Success:** HTTP `200 OK`, raw audio bytes with `Content-Type: audio/mpeg`.
  This endpoint does not return the standard JSON response envelope. The
  frontend can play the response as an audio Blob or media source.
- **Errors:** `404` if the session or completed teacher message is not found;
  AI-service errors use the standard backend error envelope.
- **Generation and storage:** Audio is generated when requested and is not
  persisted. Requesting audio again may generate it again and incur additional
  provider usage. Responses use `Cache-Control: private, no-store`.

The internal `POST /internal/v1/audio/speech` endpoint belongs to Gurukul-AI
and requires backend service authentication. It is not a frontend API.

## Planner API

All planner endpoints require a student Bearer access token. Items are scoped to
the authenticated student.

### Tasks

- `POST /api/v1/planner/tasks` creates a task. Body: `{"title":"Finish homework"}`.
- `GET /api/v1/planner/tasks` lists all tasks. Optional `status` is `all`
  (default), `active`, or `completed`.
- `PATCH /api/v1/planner/tasks/{task_id}` edits the title and/or
  `is_completed`. Send `{"is_completed":true}` to mark complete and
  `{"is_completed":false}` to unmark.
- `DELETE /api/v1/planner/tasks/{task_id}` deletes a task and returns HTTP 204.

### Calendar entries

Calendar entries can be created and listed. The date and optional time are
local calendar values; no timezone conversion is performed.

- `POST /api/v1/planner/calendar-items` creates an `event` or `test`:

  ```json
  {
    "type": "test",
    "name": "Mathematics test",
    "date": "2026-12-19",
    "time": "15:30:00",
    "note": "Chapters 1-3"
  }
  ```

  `time` and `note` are optional.
- `GET /api/v1/planner/calendar-items` lists all the student's entries. Optional
  `start_date` and `end_date` filter inclusively; provide both or neither, for
  example `/api/v1/planner/calendar-items?start_date=2026-12-01&end_date=2026-12-31`.

The route definitions and schemas are the source of truth; update this document
when the planner API contract changes.

## Independent MCQ Quiz API

All practice endpoints require a student Bearer access token. Attempts and
questions are private to the authenticated student and are separate from
classroom lesson sessions. Mathematics, Science, and English are supported
using their respective indexed curriculum material. The requested grade must
be supported by the subject's teacher.

- `POST /api/v1/quiz/attempts` creates a quiz. `subject_id` and
  `grade_level` are required; `question_count` is optional and defaults to 5
  (allowed values: 1 through 10).
  Each question gets 30 seconds. The response includes `duration_seconds`,
  `started_at`, and `expires_at`; the timer begins after the generated quiz is
  ready.
  Use the UUID in the `id` field returned by `GET /api/v1/subjects`; it is
  generated once and remains stable for that subject.
  An invalid count returns HTTP 422 with a `question_count` error explaining
  that the value must be from 1 to 10.

  ```json
  {
    "subject_id": "<subject id from GET /api/v1/subjects>",
    "grade_level": 5,
    "question_count": 5
  }
  ```

- `GET /api/v1/quiz/attempts/{attempt_id}` retrieves or resumes an attempt.
  Correct answers, explanations, and hints are not included. It also returns
  the timer fields, current `server_time`, and `is_expired`.
- `POST /api/v1/quiz/attempts/{attempt_id}/submit` submits all selected answers
  at once and immediately returns the result. Omit unanswered questions from
  `answers`; they will be recorded as unanswered. For a timeout submission,
  send `"timed_out": true`; the backend accepts it only after `expires_at`.

  ```json
  {
    "answers": [
      {
        "question_id": "<question-uuid>",
        "option_id": "option2"
      }
    ],
    "timed_out": false
  }
  ```

- `POST /api/v1/quiz/attempts/{attempt_id}/answers` submits one answer:
  `{"question_id":"<question-uuid>","option_id":"A"}`. This legacy endpoint is
  retained for compatibility; the new frontend should use the single submit
  endpoint instead.
- `GET /api/v1/quiz/attempts/{attempt_id}/results` returns each selected
  answer, the correct answer, explanation, citations, and score. Unanswered
  questions have null selected answers. It returns HTTP 409 until the quiz is
  submitted.
- `POST /api/v1/quiz/attempts/{attempt_id}/questions/{question_id}/hint`
  returns a non-answer-revealing hint.
- `POST /api/v1/quiz/attempts/{attempt_id}/retake` creates a new attempt
  linked to the completed attempt. The original result is preserved. An
  optional `question_count` (1 through 10) can override the previous count;
  the retake gets a fresh timer.

Use the existing authenticated `GET /api/v1/subjects` endpoint to populate the
subject selection UI. Attempt IDs and question IDs are UUIDs returned in the
API response.

## Classroom Subject Teachers

The existing subject catalog and classroom APIs support Mathematics, Science,
and English; no additional public endpoints are required.
`GET /api/v1/subjects` lists the enabled teachers. Start or resume a subject-specific
classroom by calling `POST /api/v1/classroom/sessions` with `subject` set to
`Mathematics`, `Science`, or `English` and the student's `grade_level`. The
response includes the teacher-specific lesson topic and session ID.

An active session is scoped to student, subject, and grade. History, lesson
position, interaction state, generated quizzes, and AI conversation context
are loaded from that session, so switching subjects never mixes their lesson
memory. Continue using the same session messages, history, MCQ-answer, and
audio endpoints for any teacher.

The independent `/api/v1/quiz/attempts` practice quiz supports Mathematics,
Science, and English with subject-specific indexed curriculum material.

## Dashboard Learning and Marks APIs

These authenticated read-only endpoints supply the dashboard's latest learning
cards and marks charts. They use classroom lesson messages, classroom MCQ
answers, and completed independent practice attempts belonging to the signed-in
student.

### Latest classroom learning

- **Method and path:** `GET /api/v1/dashboard/current-lessons`
- **Purpose:** Return the newest saved classroom lesson with a completed
  teacher response for each supported subject.
- **Response data:** An array containing `session_id`, `subject_slug`,
  `subject_name`, `lesson_topic`, `lesson_position`, `summary`, and
  `learned_at`. `summary` is the latest teacher response, whitespace-normalized
  and truncated to 320 characters. Subjects with no saved teacher response are
  omitted.
- **Errors:** `401 Unauthorized` when the access token is missing or invalid.

### Marks analytics

- **Method and path:** `GET /api/v1/dashboard/marks?period=weekly`
- **Query:** `period` is `weekly` (default) or `monthly`.
- **Purpose:** Return chart points for Mathematics, Science, and English, plus
  the all-time overall average used by the dashboard pie chart.
- **Response data:** `period`, a `subjects` array (each subject has `subject_slug`,
  `subject_name`, and `points`), `overall_average`, and
  `overall_assessment_count`. Each point contains its ISO `period_start`, chart
  `label`, `marks` (0-100 or `null` when the bucket has no marks), and
  `assessment_count`.
- Weekly points are the current UTC Monday-through-Sunday week. Monthly points
  cover the current month and the preceding five calendar months. Bucket marks
  are weighted by question count and combine completed independent practice
  attempts with classroom MCQ answers. `overall_average` is the mean of each
  assessed subject's all-time percentage; it is `null` until there are results.
- **Errors:** `401 Unauthorized` when the access token is missing or invalid;
  `422 Unprocessable Entity` for unsupported `period` values.

### Student report card

- **Method and path:** `GET /api/v1/dashboard/report-card?period=weekly`
- **Authentication:** Requires the signed-in student's bearer access token.
- **Query:** `period` is `weekly` (default) or `monthly`.
- **Purpose:** Return the data displayed on the student progress report card:
  student name, grade, roll number, subject marks, area-of-improvement note,
  overall grade, and assessment count.
- **Response data:** `period`, `student` (`display_name`, `grade_level`,
  `roll_number`), `subjects`, `improvement_note`, `overall_average`,
  `overall_grade`, and `assessment_count`. Each subject contains
  `subject_slug`, `subject_name`, `points`, and `period_average`. Points contain
  `period_start`, `label`, `marks` (0-100 or `null` when no assessment was
  recorded), and `assessment_count`.
- Weekly points cover the current UTC Monday-through-Sunday week. Monthly points
  cover the current month and the preceding five calendar months. Subject
  `period_average` is the rounded average of its recorded point percentages.
  `overall_average` and `overall_grade` use all-time marks; the report's
  `assessment_count` includes assessments only in the selected period.
  `overall_grade` is `A+` (90+), `A` (80-89), `B` (70-79), `C` (60-69),
  `D` (50-59), or `F` (below 50), and is `null` when no marks exist.
- **Errors:** `401 Unauthorized` when the access token is missing or invalid;
  `422 Unprocessable Entity` for unsupported `period` values.
