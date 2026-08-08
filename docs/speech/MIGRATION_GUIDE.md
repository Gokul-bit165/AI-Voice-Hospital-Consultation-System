# Migration Guide — Upgrading to Enterprise Speech AI Subsystem

This document guides developers and system administrators on migrating existing voice consultation setups to the new enterprise speech microservice architecture.

---

## 🔁 Key Migration Steps

### 1. Control Protocol Migration (UI-First Session Control)
Previously, the system relied on the doctor speaking the wake word `"Consultation Started"`.

**New Control Flow**:
- Frontend UI connects to WebSocket (`WS /api/v1/speech/ws/audio`).
- Doctor clicks **Start Consultation** button ➔ Frontend sends JSON message:
  ```json
  {"command": "start_consultation", "patient_id": "P-101"}
  ```
- Doctor clicks **Generate Prescription** button ➔ Frontend sends JSON message:
  ```json
  {"command": "generate_prescription"}
  ```

### 2. UI Text Stabilization Layer (Flicker-Free Dictation)
WebSocket partial updates now return `stable_prefix` and `unstable_tail`:
```json
{
  "type": "partial",
  "text": "Patient has fever and cough",
  "stable_prefix": "Patient has",
  "unstable_tail": "fever and cough",
  "confidence": 0.92,
  "health_score": 95,
  "health_band": "Excellent"
}
```
**UI Implementation**: Render `stable_prefix` in black text (committed) and `unstable_tail` in gray text (candidate).

### 3. Visual Confidence & Medicine Confirmation
Extracted medicine JSON payloads include confidence tier tags:
```json
{
  "name": "Metformin",
  "strength": "500mg",
  "frequency": "BD",
  "confidence": 0.65,
  "confidence_tier": "red",
  "requires_confirmation": true
}
```
Render **Red** tier items with a yellow/red highlight badge requiring mandatory doctor click confirmation before saving the prescription.

### 4. Self-Learning Doctor Manual Corrections
When a doctor manually edits an extracted transcript or medicine in the UI, POST to:
```http
POST /api/v1/speech/corrections/learn
Content-Type: application/json
Authorization: Bearer <token>

{
  "wrong_text": "Metfomin",
  "corrected_text": "Metformin",
  "doctor_id": "doc-123"
}
```
The AI automatically learns this preference for future transcriptions.
