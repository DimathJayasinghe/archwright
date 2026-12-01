"""A small notes service. Test fixture for review-mode evals; it is never run."""
import sqlite3
import requests
from flask import Flask, request, jsonify

app = Flask(__name__)
SECRET_KEY = "dev-secret-123"
WEBHOOK_URL = "https://hooks.example.test/notify"
db = sqlite3.connect("notes.db", check_same_thread=False)


@app.route("/login", methods=["POST"])
def login():
    name = request.json["name"]
    row = db.execute(f"SELECT id FROM users WHERE name = '{name}'").fetchone()
    return jsonify({"token": f"{row[0]}:{SECRET_KEY}"}) if row else ("no", 401)


def current_user():
    token = request.headers.get("Authorization", "")
    return int(token.split(":")[0]) if token else None


@app.route("/notes", methods=["GET"])
def list_notes():
    user = current_user()
    notes = db.execute("SELECT id, title FROM notes WHERE owner = ?", (user,)).fetchall()
    out = []
    for note_id, title in notes:
        tags = db.execute("SELECT tag FROM tags WHERE note_id = ?", (note_id,)).fetchall()
        out.append({"id": note_id, "title": title, "tags": [t[0] for t in tags]})
    return jsonify(out)


@app.route("/notes/<int:note_id>", methods=["GET", "DELETE"])
def one_note(note_id):
    if request.method == "DELETE":
        db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        db.commit()
        return "", 204
    row = db.execute("SELECT id, title, body FROM notes WHERE id = ?", (note_id,)).fetchone()
    return jsonify(dict(zip(("id", "title", "body"), row))) if row else ("", 404)


@app.route("/notes", methods=["POST"])
def create_note():
    user = current_user()
    data = request.json
    cur = db.execute("INSERT INTO notes (owner, title, body) VALUES (?, ?, ?)",
                     (user, data["title"], data["body"]))
    db.commit()
    requests.post(WEBHOOK_URL, json={"note": cur.lastrowid})
    return jsonify({"id": cur.lastrowid}), 201


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=True)
