from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, Form, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import pymysql
import bcrypt
import jwt
from datetime import datetime, timedelta
from pydantic import BaseModel
from typing import Optional, List
import os
import uuid
import shutil

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
AVATAR_DIR = os.path.join(UPLOAD_DIR, "avatars")
os.makedirs(AVATAR_DIR, exist_ok=True)

app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

DB_CONFIG = {
    "host": "localhost",
    "user": "chat_user",
    "password": "chat_pass",
    "database": "chat_db",
    "charset": "utf8mb4"
}

SECRET_KEY = "supersecretkey"
ALGORITHM = "HS256"

# Модели
class UserRegister(BaseModel):
    nickname: str
    first_name: str
    last_name: str
    phone_number: str
    email: str
    password: str

class UserLogin(BaseModel):
    nickname: str
    password: str

class ChatCreate(BaseModel):
    nickname: str

class GroupChatCreate(BaseModel):
    name: str
    members: List[str]

class MessageSend(BaseModel):
    text: str

class MessageEdit(BaseModel):
    text: str

class ProfileUpdate(BaseModel):
    nickname: Optional[str] = None
    first_name: str
    last_name: str

class StatusUpdate(BaseModel):
    status: str  # 'online' или 'offline'

def get_db():
    return pymysql.connect(**DB_CONFIG)

def create_token(user_id: int):
    payload = {"sub": str(user_id), "exp": datetime.utcnow() + timedelta(days=7)}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

def get_current_user(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")
    token = authorization.split(" ")[1]
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return int(payload.get("sub"))
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

# Регистрация / вход (без изменений)
@app.post("/register")
async def register(user: UserRegister):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM users WHERE nickname = %s", (user.nickname,))
            if cursor.fetchone():
                raise HTTPException(status_code=400, detail="Nickname already exists")
            password_hash = bcrypt.hashpw(user.password.encode('utf-8'), bcrypt.gensalt())
            cursor.execute(
                "INSERT INTO users (nickname, first_name, last_name, phone_number, email, password_hash) VALUES (%s, %s, %s, %s, %s, %s)",
                (user.nickname, user.first_name, user.last_name, user.phone_number, user.email, password_hash)
            )
            conn.commit()
            return {"message": "User registered successfully"}
    finally:
        conn.close()

@app.post("/login")
async def login(user: UserLogin):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id, password_hash FROM users WHERE nickname = %s", (user.nickname,))
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=401, detail="Invalid credentials")
            user_id, password_hash = row
            if not bcrypt.checkpw(user.password.encode('utf-8'), password_hash.encode('utf-8')):
                raise HTTPException(status_code=401, detail="Invalid credentials")
            token = create_token(user_id)
            return {"token": token, "user_id": user_id}
    finally:
        conn.close()

@app.get("/me")
async def get_me(user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id, nickname, first_name, last_name, phone_number, email, avatar_url FROM users WHERE id = %s", (user_id,))
            user = cursor.fetchone()
            if not user:
                raise HTTPException(status_code=404, detail="User not found")
            return {
                "id": user[0],
                "nickname": user[1],
                "first_name": user[2],
                "last_name": user[3],
                "phone_number": user[4],
                "email": user[5],
                "avatar_url": user[6]
            }
    finally:
        conn.close()

@app.put("/profile")
async def update_profile(profile: ProfileUpdate, user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if profile.nickname:
                cursor.execute("SELECT id FROM users WHERE nickname = %s AND id != %s", (profile.nickname, user_id))
                if cursor.fetchone():
                    raise HTTPException(status_code=400, detail="Nickname already taken")
                cursor.execute("UPDATE users SET nickname = %s WHERE id = %s", (profile.nickname, user_id))
            cursor.execute("UPDATE users SET first_name = %s, last_name = %s WHERE id = %s",
                           (profile.first_name, profile.last_name, user_id))
            conn.commit()
            return {"message": "Profile updated"}
    finally:
        conn.close()

@app.post("/profile/avatar")
async def upload_avatar(file: UploadFile = File(...), user_id: int = Depends(get_current_user)):
    if file.content_type and not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="File must be an image")
    ext = os.path.splitext(file.filename)[1] if file.filename else ".jpg"
    if ext.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
        ext = ".jpg"
    unique_name = f"{uuid.uuid4()}{ext}"
    file_path = os.path.join(AVATAR_DIR, unique_name)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    avatar_url = f"/uploads/avatars/{unique_name}"
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("UPDATE users SET avatar_url = %s WHERE id = %s", (avatar_url, user_id))
            conn.commit()
    finally:
        conn.close()
    return {"avatar_url": avatar_url}

# Глобальный статус пользователя (во всех его чатах)
@app.put("/users/me/status")
async def set_global_status(status_data: StatusUpdate, user_id: int = Depends(get_current_user)):
    if status_data.status not in ("online", "offline"):
        raise HTTPException(status_code=400, detail="Status must be 'online' or 'offline'")
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("UPDATE chat_members SET status = %s WHERE user_id = %s",
                           (status_data.status, user_id))
            conn.commit()
            return {"message": "Global status updated"}
    finally:
        conn.close()

# Чаты
@app.post("/chats/create")
async def create_chat(chat: ChatCreate, user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM users WHERE nickname = %s", (chat.nickname,))
            other = cursor.fetchone()
            if not other:
                raise HTTPException(status_code=404, detail="User not found")
            other_id = other[0]
            if other_id == user_id:
                raise HTTPException(status_code=400, detail="Cannot chat with yourself")
            cursor.execute("""
                SELECT cm1.chat_id 
                FROM chat_members cm1
                JOIN chat_members cm2 ON cm1.chat_id = cm2.chat_id
                WHERE cm1.user_id = %s AND cm2.user_id = %s
                AND cm1.chat_id IN (SELECT id FROM chats WHERE is_group = FALSE)
            """, (user_id, other_id))
            existing = cursor.fetchone()
            if existing:
                return {"chat_id": existing[0], "message": "Chat already exists"}
            cursor.execute("INSERT INTO chats (is_group) VALUES (FALSE)")
            chat_id = cursor.lastrowid
            cursor.execute("INSERT INTO chat_members (user_id, chat_id) VALUES (%s, %s)", (user_id, chat_id))
            cursor.execute("INSERT INTO chat_members (user_id, chat_id) VALUES (%s, %s)", (other_id, chat_id))
            conn.commit()
            return {"chat_id": chat_id, "message": "Chat created"}
    finally:
        conn.close()

@app.post("/chats/group")
async def create_group(chat: GroupChatCreate, user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id, nickname FROM users WHERE nickname IN %s", (tuple(chat.members),))
            existing_users = cursor.fetchall()
            if len(existing_users) != len(chat.members):
                raise HTTPException(status_code=400, detail="Some users not found")
            cursor.execute("SELECT id, nickname FROM users WHERE id = %s", (user_id,))
            creator = cursor.fetchone()
            if not creator:
                raise HTTPException(status_code=404, detail="Creator not found")
            creator_id, creator_nick = creator
            if creator_nick in chat.members:
                raise HTTPException(status_code=400, detail="You cannot add yourself to members list")
            cursor.execute("INSERT INTO chats (name, is_group) VALUES (%s, TRUE)", (chat.name,))
            chat_id = cursor.lastrowid
            cursor.execute("INSERT INTO chat_members (user_id, chat_id) VALUES (%s, %s)", (creator_id, chat_id))
            for user in existing_users:
                cursor.execute("INSERT INTO chat_members (user_id, chat_id) VALUES (%s, %s)", (user[0], chat_id))
            conn.commit()
            return {"chat_id": chat_id, "name": chat.name, "message": "Group created"}
    finally:
        conn.close()

@app.get("/chats")
async def get_chats(user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT c.id, c.name, c.is_group
                FROM chats c
                JOIN chat_members cm ON c.id = cm.chat_id
                WHERE cm.user_id = %s
                ORDER BY c.id DESC
            """, (user_id,))
            chats = cursor.fetchall()
            result = []
            for chat in chats:
                chat_id, name, is_group = chat
                if is_group:
                    result.append({
                        "id": chat_id,
                        "name": name,
                        "is_group": True,
                        "other_avatar_url": None
                    })
                else:
                    cursor.execute("""
                        SELECT u.nickname, u.avatar_url FROM users u
                        JOIN chat_members cm ON u.id = cm.user_id
                        WHERE cm.chat_id = %s AND u.id != %s
                    """, (chat_id, user_id))
                    others = cursor.fetchall()
                    other_nickname = others[0][0] if others else "Unknown"
                    other_avatar = others[0][1] if others else None
                    result.append({
                        "id": chat_id,
                        "name": other_nickname,
                        "is_group": False,
                        "other_avatar_url": other_avatar
                    })
            return result
    finally:
        conn.close()

@app.get("/chats/{chat_id}")
async def get_chat_info(chat_id: int, user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT is_group, name FROM chats WHERE id = %s", (chat_id,))
            chat = cursor.fetchone()
            if not chat:
                raise HTTPException(status_code=404, detail="Chat not found")
            is_group, name = chat

            if is_group:
                cursor.execute("SELECT COUNT(*) FROM chat_members WHERE chat_id = %s", (chat_id,))
                members_count = cursor.fetchone()[0]
                return {
                    "is_group": True,
                    "name": name,
                    "avatar_url": None,
                    "status": f"{members_count} участников",
                    "members_count": members_count
                }
            else:
                cursor.execute("""
                    SELECT u.nickname, u.avatar_url, cm.status
                    FROM users u
                    JOIN chat_members cm ON u.id = cm.user_id
                    WHERE cm.chat_id = %s AND u.id != %s
                """, (chat_id, user_id))
                other = cursor.fetchone()
                if not other:
                    raise HTTPException(status_code=404, detail="Interlocutor not found")
                other_nickname, other_avatar, other_status = other
                return {
                    "is_group": False,
                    "name": other_nickname,
                    "avatar_url": other_avatar,
                    "status": "в сети" if other_status == "online" else "не в сети"
                }
    finally:
        conn.close()

@app.put("/chats/{chat_id}/status")
async def update_chat_status(chat_id: int, status_data: StatusUpdate, user_id: int = Depends(get_current_user)):
    """Обновить статус в конкретном чате (оставим для обратной совместимости)"""
    if status_data.status not in ("online", "offline"):
        raise HTTPException(status_code=400, detail="Status must be 'online' or 'offline'")
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("UPDATE chat_members SET status = %s WHERE chat_id = %s AND user_id = %s",
                           (status_data.status, chat_id, user_id))
            conn.commit()
            return {"message": "Status updated"}
    finally:
        conn.close()

@app.get("/chats/{chat_id}/messages")
async def get_messages(chat_id: int, limit: int = 50, offset: int = 0, user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM chat_members WHERE chat_id = %s AND user_id = %s", (chat_id, user_id))
            if not cursor.fetchone():
                raise HTTPException(status_code=403, detail="Not a member of this chat")
            cursor.execute("""
                SELECT m.id, m.text, m.sender_id, u.nickname, u.avatar_url, m.file_url, m.file_type, m.sent_at
                FROM messages m
                JOIN users u ON m.sender_id = u.id
                WHERE m.chat_id = %s
                ORDER BY m.sent_at ASC
                LIMIT %s OFFSET %s
            """, (chat_id, limit, offset))
            messages = cursor.fetchall()
            return [
                {
                    "id": msg[0],
                    "text": msg[1],
                    "sender_id": msg[2],
                    "sender_nickname": msg[3],
                    "sender_avatar_url": msg[4],
                    "file_url": msg[5],
                    "file_type": msg[6],
                    "sent_at": str(msg[7])
                }
                for msg in messages
            ]
    finally:
        conn.close()

@app.post("/chats/{chat_id}/messages")
async def send_message(chat_id: int, msg: MessageSend, user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM chat_members WHERE chat_id = %s AND user_id = %s", (chat_id, user_id))
            if not cursor.fetchone():
                raise HTTPException(status_code=403, detail="Not a member")
            cursor.execute(
                "INSERT INTO messages (text, sender_id, chat_id) VALUES (%s, %s, %s)",
                (msg.text, user_id, chat_id)
            )
            conn.commit()
            return {"message": "Sent"}
    finally:
        conn.close()

@app.put("/messages/{message_id}")
async def edit_message(message_id: int, msg: MessageEdit, user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT sender_id, file_url FROM messages WHERE id = %s", (message_id,))
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Message not found")
            if row[0] != user_id:
                raise HTTPException(status_code=403, detail="Not your message")
            if row[1]:
                raise HTTPException(status_code=400, detail="Cannot edit file messages")
            cursor.execute("UPDATE messages SET text = %s WHERE id = %s", (msg.text, message_id))
            conn.commit()
            return {"message": "Updated"}
    finally:
        conn.close()

@app.delete("/messages/{message_id}")
async def delete_message(message_id: int, user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT sender_id FROM messages WHERE id = %s", (message_id,))
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Message not found")
            if row[0] != user_id:
                raise HTTPException(status_code=403, detail="Not your message")
            cursor.execute("DELETE FROM messages WHERE id = %s", (message_id,))
            conn.commit()
            return {"message": "Deleted"}
    finally:
        conn.close()

@app.post("/chats/{chat_id}/files")
async def upload_file(chat_id: int, file: UploadFile = File(...), user_id: int = Depends(get_current_user)):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id FROM chat_members WHERE chat_id = %s AND user_id = %s", (chat_id, user_id))
            if not cursor.fetchone():
                raise HTTPException(status_code=403, detail="Not a member")
            ext = os.path.splitext(file.filename)[1] if file.filename else ""
            unique_name = f"{uuid.uuid4()}{ext}"
            file_path = os.path.join(UPLOAD_DIR, unique_name)
            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            file_url = f"/uploads/{unique_name}"
            mime = file.content_type or ""
            file_type = "image" if mime.startswith("image/") else "file"
            cursor.execute(
                "INSERT INTO messages (text, sender_id, chat_id, file_url, file_type) VALUES (%s, %s, %s, %s, %s)",
                (file.filename or "file", user_id, chat_id, file_url, file_type)
            )
            conn.commit()
            return {"message": "File uploaded", "file_url": file_url, "file_type": file_type, "filename": file.filename}
    finally:
        conn.close()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)