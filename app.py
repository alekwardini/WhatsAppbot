from flask import Flask, request, jsonify
from twilio.twiml.messaging_response import MessagingResponse
from openai import OpenAI
import pandas as pd
import os 
# ---------------------------------------------------------
# 1. LOAD EXCEL DATABASE
# ---------------------------------------------------------

EXCEL_PATH = "conference parent prof-3.xlsx"

students = pd.read_excel(EXCEL_PATH, sheet_name="Students")
teachers = pd.read_excel(EXCEL_PATH, sheet_name="Teachers")
links = pd.read_excel(EXCEL_PATH, sheet_name="Student_Teachers")
slots = pd.read_excel(EXCEL_PATH, sheet_name="Timeslots")


# ---------------------------------------------------------
# 2. STUDENT FUNCTIONS
# ---------------------------------------------------------

def find_student(full_name):
    df = students.copy()
    df["full_name"] = df["nom eleve"].str.strip() + " " + df["prenom eleve"].str.strip()
    match = df[df["full_name"].str.lower() == full_name.lower()]
    return None if match.empty else match.iloc[0].to_dict()

def get_student_teachers(student_id):
    teacher_ids = links[links["id student"] == student_id]["id prof"].tolist()
    return teachers[teachers["id prof"].isin(teacher_ids)].to_dict(orient="records")

def get_available_slots(teacher_id):
    df = slots[
        (slots["teacher_id"] == teacher_id) &
        (slots["etat"].str.lower() == "available")
    ]
    return df.to_dict(orient="records")

def book_slot(slot_id):
    idx = slots[slots["slot_id"] == slot_id].index
    if len(idx) == 0:
        return False
    slots.at[idx[0], "etat"] = "booked"
    return True

def save_slots():
    with pd.ExcelWriter(EXCEL_PATH, engine='openpyxl', mode='a', if_sheet_exists='replace') as writer:
        slots.to_excel(writer, sheet_name="Timeslots", index=False)


# ---------------------------------------------------------
# 3. CHATGPT CLIENT
# ---------------------------------------------------------

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

def ask_gpt(messages):
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=messages
    )
    return response.choices[0].message["content"]


# ---------------------------------------------------------
# 4. FLASK SERVER + WHATSAPP WEBHOOK
# ---------------------------------------------------------

app = Flask(__name__)

SESSIONS = {}   # store conversation states per phone number


@app.route("/whatsapp", methods=["POST"])
def whatsapp():
    incoming = request.form.get("Body")
    sender = request.form.get("From")

    if sender not in SESSIONS:
        SESSIONS[sender] = {"stage": "ask_name"}

    session = SESSIONS[sender]
    resp = MessagingResponse()

    # -------------------------------------------------
    # STAGE 1 — Ask for student name
    # -------------------------------------------------
    if session["stage"] == "ask_name":
        resp.message("Bonjour! Quel est le nom complet de votre enfant ?")
        session["stage"] = "waiting_name"
        return str(resp)

    if session["stage"] == "waiting_name":
        student = find_student(incoming)
        if student is None:
            resp.message("❌ Nom introuvable. Merci d'essayer encore.")
            return str(resp)

        session["student"] = student
        teachers_list = get_student_teachers(student["id"])

        msg = "Voici les professeurs de votre enfant:\n\n"
        for i, t in enumerate(teachers_list, start=1):
            msg += f"{i}. {t['nom du prof']} — {t['sujet']}\n"

        resp.message(msg + "\nChoisissez un numéro.")
        session["teachers"] = teachers_list
        session["stage"] = "choose_teacher"
        return str(resp)

    # -------------------------------------------------
    # STAGE 2 — Choose teacher
    # -------------------------------------------------
    if session["stage"] == "choose_teacher":
        try:
            index = int(incoming) - 1
            teacher = session["teachers"][index]
        except:
            resp.message("❌ Choix invalide. Essayez encore.")
            return str(resp)

        session["teacher"] = teacher
        available = get_available_slots(teacher["id prof"])

        if not available:
            resp.message("❌ Aucun créneau disponible pour ce professeur.")
            return str(resp)

        msg = "Créneaux disponibles:\n\n"
        for i, s in enumerate(available, start=1):
            msg += f"{i}. {s['date']} de {s['temp_depart']} à {s['temp_fin']}\n"

        resp.message(msg + "\nChoisissez un numéro.")
        session["slots"] = available
        session["stage"] = "choose_slot"
        return str(resp)

    # -------------------------------------------------
    # STAGE 3 — Choose slot
    # -------------------------------------------------
    if session["stage"] == "choose_slot":
        try:
            index = int(incoming) - 1
            slot = session["slots"][index]
        except:
            resp.message("❌ Choix invalide. Essayez encore.")
            return str(resp)

        book_slot(slot["slot_id"])
        save_slots()

        zoom = session["teacher"]["zoom lien"]
        resp.message(
            f"✅ Créneau réservé !\n\n"
            f"📅 {slot['date']}\n"
            f"🕒 {slot['temp_depart']} → {slot['temp_fin']}\n"
            f"👨‍🏫 {session['teacher']['nom du prof']}\n"
            f"🔗 Lien Zoom : {zoom}\n\n"
            f"Merci d'avoir réservé via WhatsApp !"
        )

        # Reset session
        SESSIONS[sender] = {"stage": "ask_name"}

        return str(resp)

    return str(resp)


# ---------------------------------------------------------
# 5. RUN SERVER
# ---------------------------------------------------------

if __name__ == "__main__":
    app.run(port=5000, debug=True)
