import os
import time
from flask import Flask, jsonify, render_template, request
from werkzeug.utils import secure_filename
import pyodbc
from datetime import datetime

app = Flask(__name__)
app.json.ensure_ascii = False

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "images")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

def get_db_connection():
    db_path = os.path.join(BASE_DIR, "бд.accdb")
    conn_str = (
        r"DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};"
        f"DBQ={db_path};"
    )
    return pyodbc.connect(conn_str)

def save_uploaded_image(file):
    if file and file.filename != "":
        filename = secure_filename(file.filename)
        if not filename:
            filename = "dish.jpg"
        unique_name = f"{int(time.time())}_{filename}"
        file.save(os.path.join(app.config["UPLOAD_FOLDER"], unique_name))
        return unique_name
    return None

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/staff")
def staff_panel():
    return render_template("sotrudnic.html")

# --- МЕНЮ И ЗАКАЗЫ ДЛЯ КЛИЕНТА ---

@app.route("/api/menu", methods=["GET"])
def get_menu():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        query = """
            SELECT B.ID_Bludo, B.Название, K.Название_категории, C.Название_цеха, B.Описание, B.Вес_объем, B.Цена, B.Картинка
            FROM ((Bludo AS B
            LEFT JOIN Kategory AS K ON B.ID_Kategory = K.ID_Kategory)
            LEFT JOIN Ceh AS C ON B.ID_Ceh = C.ID_Ceh)
            WHERE B.Доступность = True;
        """
        cursor.execute(query)
        menu = [{
            "ID_Bludo": r[0],
            "Название": r[1],
            "Категория": r[2] if r[2] else "Без категории",
            "Цех": r[3] if r[3] else "Кухня",
            "Описание": r[4] if r[4] else "",
            "Вес_объем": r[5] if r[5] else "",
            "Цена": float(r[6]) if r[6] else 0.0,
            "Картинка": r[7].strip('" ') if r[7] else ""
        } for r in cursor.fetchall()]
        cursor.close()
        conn.close()
        return jsonify(menu)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/orders/create", methods=["POST"])
def create_order():
    try:
        data = request.json
        name = data.get("client_name")
        phone = data.get("client_phone")
        table_num = int(data.get("table_num", 0))
        items = data.get("items", [])
        total_price = float(data.get("total_price", 0))

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT ID_Client FROM Client WHERE Телефон = ?", (phone,))
        client_row = cursor.fetchone()
        if client_row:
            client_id = client_row[0]
        else:
            cursor.execute("INSERT INTO Client (Имя, Телефон) VALUES (?, ?)", (name, phone))
            cursor.execute("SELECT @@IDENTITY")
            client_id = cursor.fetchone()[0]

        cursor.execute("SELECT TOP 1 ID_Sotr FROM Sotrudnic")
        sotr_row = cursor.fetchone()
        sotr_id = sotr_row[0] if sotr_row else 1

        current_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor.execute(
            """INSERT INTO Zakaz (ID_Client, ID_Sotr, Дата_время_оформления, Номер_столика, Текущий_статус, Итоговая_сумма) 
               VALUES (?, ?, ?, ?, ?, ?)""",
            (client_id, sotr_id, current_date, table_num, "принят", total_price)
        )
        cursor.execute("SELECT @@IDENTITY")
        zakaz_id = cursor.fetchone()[0]

        for item in items:
            cursor.execute(
                """INSERT INTO Posic_zakaza (ID_Zakaz, ID_Bludo, Количество, Цена_продажи, Статус_приготовления) 
                   VALUES (?, ?, ?, ?, ?)""",
                (zakaz_id, int(item["id"]), int(item["qty"]), float(item["price"]), "ожидает")
            )

        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True, "zakaz_id": zakaz_id})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# --- ЗАКАЗЫ ДЛЯ СОТРУДНИКА (С СОСТАВОМ БЛЮД) ---

@app.route("/api/staff/orders", methods=["GET"])
def get_staff_orders():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        query = """
            SELECT Z.ID_Zakaz, Z.Дата_время_оформления, C.Имя, C.Телефон, Z.Номер_столика, Z.Текущий_статус, Z.Итоговая_сумма
            FROM Zakaz AS Z
            LEFT JOIN Client AS C ON Z.ID_Client = C.ID_Client
            ORDER BY Z.ID_Zakaz DESC;
        """
        cursor.execute(query)
        rows = cursor.fetchall()

        orders = []
        for r in rows:
            z_id = r[0]
            cursor.execute("""
                SELECT B.Название, P.Количество
                FROM Posic_zakaza AS P
                LEFT JOIN Bludo AS B ON P.ID_Bludo = B.ID_Bludo
                WHERE P.ID_Zakaz = ?
            """, (z_id,))
            dishes = [f"{d[0]} (×{d[1]})" for d in cursor.fetchall() if d[0]]

            orders.append({
                "ID_Zakaz": z_id,
                "Дата": str(r[1]),
                "Клиент": r[2] if r[2] else "Гость",
                "Телефон": r[3] if r[3] else "",
                "Столик": r[4] if r[4] else 0,
                "Статус": r[5],
                "Сумма": float(r[6]) if r[6] else 0.0,
                "Состав": ", ".join(dishes) if dishes else "—"
            })

        cursor.close()
        conn.close()
        return jsonify(orders)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/staff/edit_order", methods=["POST"])
def edit_order():
    try:
        d = request.json
        zakaz_id = int(d["zakaz_id"])
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE Zakaz SET Номер_столика = ?, Итоговая_сумма = ? WHERE ID_Zakaz = ?",
            (int(d["table"]), float(d["sum"]), zakaz_id)
        )
        cursor.execute("SELECT ID_Client FROM Zakaz WHERE ID_Zakaz = ?", (zakaz_id,))
        row = cursor.fetchone()
        if row and row[0]:
            cursor.execute("UPDATE Client SET Имя = ?, Телефон = ? WHERE ID_Client = ?", (d["client"], d["phone"], row[0]))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/delete_order", methods=["POST"])
def delete_order():
    try:
        zakaz_id = int(request.json.get("zakaz_id"))
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM Posic_zakaza WHERE ID_Zakaz = ?", (zakaz_id,))
        cursor.execute("DELETE FROM Zakaz WHERE ID_Zakaz = ?", (zakaz_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# --- МЕНЮ И КАРТИНКИ (BLUDO) ---

@app.route("/api/staff/menu", methods=["GET"])
def get_staff_menu():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT ID_Bludo, Название, Описание, Вес_объем, Цена, Доступность, Картинка FROM Bludo ORDER BY ID_Bludo")
        menu = [{
            "ID_Bludo": r[0],
            "Название": r[1],
            "Описание": r[2] or "",
            "Вес_объем": r[3] or "",
            "Цена": float(r[4]) if r[4] else 0.0,
            "Доступность": bool(r[5]),
            "Картинка": r[6].strip('" ') if r[6] else ""
        } for r in cursor.fetchall()]
        cursor.close()
        conn.close()
        return jsonify(menu)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/staff/add_dish", methods=["POST"])
def add_dish():
    try:
        category = request.form.get("category")
        ceh = request.form.get("ceh")
        name = request.form.get("name")
        description = request.form.get("description", "")
        weight = request.form.get("weight", "")
        price = float(request.form.get("price", 0))

        image_file = request.files.get("image")
        image_url = request.form.get("image_url", "").strip()
        saved_image = save_uploaded_image(image_file) or image_url

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT ID_Kategory FROM Kategory WHERE Название_категории = ?", (category,))
        cat_row = cursor.fetchone()
        if cat_row:
            cat_id = cat_row[0]
        else:
            cursor.execute("INSERT INTO Kategory (Название_категории) VALUES (?)", (category,))
            cursor.execute("SELECT @@IDENTITY")
            cat_id = cursor.fetchone()[0]

        cursor.execute("SELECT ID_Ceh FROM Ceh WHERE Название_цеха = ?", (ceh,))
        ceh_row = cursor.fetchone()
        if ceh_row:
            ceh_id = ceh_row[0]
        else:
            cursor.execute("INSERT INTO Ceh (Название_цеха) VALUES (?)", (ceh,))
            cursor.execute("SELECT @@IDENTITY")
            ceh_id = cursor.fetchone()[0]

        cursor.execute(
            """INSERT INTO Bludo (ID_Kategory, ID_Ceh, Название, Описание, Вес_объем, Цена, Доступность, Картинка) 
               VALUES (?, ?, ?, ?, ?, ?, True, ?)""",
            (cat_id, ceh_id, name, description, weight, price, saved_image)
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/edit_dish", methods=["POST"])
def edit_dish():
    try:
        dish_id = int(request.form.get("id"))
        name = request.form.get("name")
        description = request.form.get("description", "")
        weight = request.form.get("weight", "")
        price = float(request.form.get("price", 0))
        available = request.form.get("available") in ("true", "True", "1", "on")

        image_file = request.files.get("image")
        image_url = request.form.get("image_url", "").strip()
        saved_image = save_uploaded_image(image_file) or image_url

        conn = get_db_connection()
        cursor = conn.cursor()

        if saved_image:
            cursor.execute(
                "UPDATE Bludo SET Название = ?, Описание = ?, Вес_объем = ?, Цена = ?, Доступность = ?, Картинка = ? WHERE ID_Bludo = ?",
                (name, description, weight, price, available, saved_image, dish_id)
            )
        else:
            cursor.execute(
                "UPDATE Bludo SET Название = ?, Описание = ?, Вес_объем = ?, Цена = ?, Доступность = ? WHERE ID_Bludo = ?",
                (name, description, weight, price, available, dish_id)
            )

        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/delete_dish", methods=["POST"])
def delete_dish():
    try:
        dish_id = int(request.json.get("id"))
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM Posic_zakaza WHERE ID_Bludo = ?", (dish_id,))
        cursor.execute("DELETE FROM Bludo WHERE ID_Bludo = ?", (dish_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/employees", methods=["GET"])
def get_employees():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        query = """
            SELECT S.ID_Sotr, S.ФИО, S.Должность, S.Телефон, C.Название_цеха
            FROM Sotrudnic AS S
            LEFT JOIN Ceh AS C ON S.ID_Ceh = C.ID_Ceh
            ORDER BY S.ID_Sotr
        """
        cursor.execute(query)
        staff = [{
            "id": r[0],
            "fio": r[1] or "",
            "role": r[2] or "",
            "phone": r[3] or "",
            "ceh": r[4] or "Основной"
        } for r in cursor.fetchall()]
        cursor.close()
        conn.close()
        return jsonify(staff)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/staff/add_employee", methods=["POST"])
def add_employee():
    try:
        d = request.json
        fio = d.get("fio", "").strip()
        role = d.get("role", "").strip()
        phone = d.get("phone", "").strip()
        ceh_name = d.get("ceh", "Горячий цех").strip()

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT ID_Ceh FROM Ceh WHERE Название_цеха = ?", (ceh_name,))
        ceh_row = cursor.fetchone()
        if ceh_row:
            ceh_id = ceh_row[0]
        else:
            cursor.execute("INSERT INTO Ceh (Название_цеха) VALUES (?)", (ceh_name,))
            cursor.execute("SELECT @@IDENTITY")
            ceh_id = cursor.fetchone()[0]

        cursor.execute(
            "INSERT INTO Sotrudnic (ID_Ceh, ФИО, Должность, Телефон) VALUES (?, ?, ?, ?)",
            (ceh_id, fio, role, phone)
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/edit_employee", methods=["POST"])
def edit_employee():
    try:
        d = request.json
        sotr_id = int(d["id"])
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE Sotrudnic SET ФИО = ?, Должность = ?, Телефон = ? WHERE ID_Sotr = ?",
            (d["fio"], d["role"], d["phone"], sotr_id)
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/delete_employee", methods=["POST"])
def delete_employee():
    try:
        sotr_id = int(request.json.get("id"))
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM Sotrudnic WHERE ID_Sotr = ?", (sotr_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/warehouse", methods=["GET"])
def get_warehouse():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT ID_Ingred, Название, Единица_измерения, Текущий_остаток FROM Ingredient ORDER BY ID_Ingred")
        items = [{"id": r[0], "name": r[1], "unit": r[2], "stock": float(r[3])} for r in cursor.fetchall()]
        cursor.close()
        conn.close()
        return jsonify(items)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/staff/add_supply", methods=["POST"])
def add_supply():
    try:
        d = request.json
        ing_name = d.get("ingred_name")
        unit = d.get("unit", "кг")
        supplier = d.get("supplier", "")
        qty = float(d.get("qty", 0))
        price = float(d.get("buy_price", 0))

        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT ID_Ingred, Текущий_остаток FROM Ingredient WHERE Название = ?", (ing_name,))
        row = cursor.fetchone()
        if row:
            ing_id = row[0]
            new_stock = float(row[1]) + qty
            cursor.execute("UPDATE Ingredient SET Текущий_остаток = ? WHERE ID_Ingred = ?", (new_stock, ing_id))
        else:
            cursor.execute("INSERT INTO Ingredient (Название, Единица_измерения, Текущий_остаток) VALUES (?, ?, ?)", (ing_name, unit, qty))
            cursor.execute("SELECT @@IDENTITY")
            ing_id = cursor.fetchone()[0]

        current_date = datetime.now().strftime("%Y-%m-%d")
        cursor.execute(
            "INSERT INTO Postavka (ID_Ingred, Дата_поставки, Поставщик, Количество, Закупочная_цена, Общая_сумма) VALUES (?, ?, ?, ?, ?, ?)",
            (ing_id, current_date, supplier, qty, price, qty * price)
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/edit_ingredient", methods=["POST"])
def edit_ingredient():
    try:
        d = request.json
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE Ingredient SET Название = ?, Единица_измерения = ?, Текущий_остаток = ? WHERE ID_Ingred = ?",
            (d["name"], d["unit"], float(d["stock"]), int(d["id"]))
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/staff/delete_ingredient", methods=["POST"])
def delete_ingredient():
    try:
        ing_id = int(request.json.get("id"))
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM Postavka WHERE ID_Ingred = ?", (ing_id,))
        cursor.execute("DELETE FROM Ingredient WHERE ID_Ingred = ?", (ing_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
# --- ДОПОЛНИТЕЛЬНОЕ REST API ДЛЯ РАБОТЫ САЙТА ---

@app.route("/api/health", methods=["GET"])
def api_health():
    return jsonify({
        "status": "ok",
        "service": "Cafe Web API",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })

@app.route("/api/categories", methods=["GET"])
def api_categories():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT ID_Kategory, Название_категории FROM Kategory ORDER BY ID_Kategory")
        categories = [{"id": r[0], "name": r[1]} for r in cursor.fetchall()]
        cursor.close()
        conn.close()
        return jsonify({"success": True, "categories": categories})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/orders/<int:zakaz_id>", methods=["GET"])
def api_order_details(zakaz_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT Z.ID_Zakaz, Z.Дата_время_оформления, C.Имя, C.Телефон, Z.Номер_столика, Z.Итоговая_сумма
            FROM Zakaz AS Z
            LEFT JOIN Client AS C ON Z.ID_Client = C.ID_Client
            WHERE Z.ID_Zakaz = ?
        """, (zakaz_id,))
        row = cursor.fetchone()
        if not row:
            cursor.close()
            conn.close()
            return jsonify({"success": False, "error": "Заказ не найден"}), 404

        cursor.execute("""
            SELECT B.ID_Bludo, B.Название, P.Количество, P.Цена_продажи
            FROM Posic_zakaza AS P
            LEFT JOIN Bludo AS B ON P.ID_Bludo = B.ID_Bludo
            WHERE P.ID_Zakaz = ?
        """, (zakaz_id,))
        items = [{"id": r[0], "name": r[1], "qty": r[2], "price": float(r[3])} for r in cursor.fetchall()]

        cursor.close()
        conn.close()
        return jsonify({
            "success": True,
            "order": {
                "id": row[0],
                "date": str(row[1]),
                "client": row[2],
                "phone": row[3],
                "table": row[4],
                "total": float(row[5]),
                "items": items
            }
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/stats", methods=["GET"])
def api_stats():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*), SUM(Итоговая_сумма) FROM Zakaz")
        z_row = cursor.fetchone()
        cursor.execute("SELECT COUNT(*) FROM Bludo WHERE Доступность = True")
        b_row = cursor.fetchone()
        cursor.close()
        conn.close()
        return jsonify({
            "success": True,
            "total_orders": z_row[0] or 0,
            "total_revenue": float(z_row[1]) if z_row[1] else 0.0,
            "active_dishes": b_row[0] or 0
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True)
