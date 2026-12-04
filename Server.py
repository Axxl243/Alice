import os
import uuid
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Flask, flash, render_template, request, url_for, redirect, session, abort
from flask_wtf import FlaskForm
from flask_wtf.csrf import CSRFProtect, CSRFError
from wtforms import StringField, PasswordField, SubmitField, BooleanField
from wtforms.validators import InputRequired, Email, Length, EqualTo, DataRequired

from werkzeug.security import generate_password_hash, check_password_hash

from config_Server import config

from flask_mysqldb import MySQL

# variables globales
app = Flask(__name__)
app.config.from_object(config)

# Seguridad de la cookie de sesión
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,   # JavaScript no puede leer la cookie
    SESSION_COOKIE_SAMESITE="Lax",  # no se envía desde otros sitios en peticiones peligrosas
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,  # tamaño máximo de una subida: 2 MB
)

# Protección CSRF para TODOS los formularios POST (cada <form> debe llevar el token)
csrf = CSRFProtect(app)

database = MySQL(app)


# ---------- Roles de usuario ----------
def obtener_rol(correo):
    """Lee el rol del usuario DIRECTO de la base de datos (no de la cookie)."""
    cursor = database.connection.cursor()
    cursor.execute("SELECT rol FROM usuarios WHERE email_user = %s", (correo,))
    fila = cursor.fetchone()
    cursor.close()
    return fila[0] if fila else None


def rol_requerido(*roles_permitidos):
    """Decorador: solo deja pasar a usuarios con sesión y con uno de los roles indicados."""
    def decorador(funcion):
        @wraps(funcion)
        def envoltura(*args, **kwargs):
            # 1) ¿Hay sesión iniciada?
            if not session.get("emailUser"):
                flash("Inicia sesión para continuar", "warning")
                return redirect(url_for("login"))

            # 2) ¿Qué rol tiene realmente en la base de datos?
            rol = obtener_rol(session["emailUser"])
            if rol is None:                      # la cuenta ya no existe
                session.clear()
                flash("No se encontró tu cuenta", "danger")
                return redirect(url_for("login"))

            # 3) ¿Su rol está permitido en esta ruta?
            if rol not in roles_permitidos:
                abort(403)

            return funcion(*args, **kwargs)
        return envoltura
    return decorador


@app.errorhandler(403)
def sin_permiso(error):
    return render_template("403.html"), 403


@app.errorhandler(413)
def archivo_muy_grande(error):
    flash("El archivo es demasiado grande (máximo 2 MB)", "danger")
    return redirect(url_for("admin"))


@app.errorhandler(CSRFError)
def token_invalido(error):
    flash("El formulario expiró o no es válido. Inténtalo de nuevo.", "danger")
    return redirect(url_for("index"))

def consultar_lista(sql):
    """Devuelve una lista de textos a partir de una consulta de una sola columna."""
    try:
        cursor = database.connection.cursor()
        cursor.execute(sql)
        filas = cursor.fetchall()
        cursor.close()
        return [f[0] for f in filas]
    except Exception as e:
        print(f"Error al consultar el menú: {e}")
        return []


# Hace que las listas del menú estén disponibles en TODAS las plantillas.
# Salen de la base de datos: si agregas una categoría o marca, aparece sola.
@app.context_processor
def datos_globales():
    return {
        "categorias_menu": consultar_lista("SELECT nombre FROM categorias ORDER BY nombre"),
        "marcas_menu": consultar_lista("SELECT nombre FROM companias ORDER BY nombre"),
    }


def listar_productos(busqueda=None, categoria=None, marca=None, limite=12):
    """Consulta productos con filtros opcionales (consulta parametrizada)."""
    sql = """
        SELECT p.id_producto, p.nombre, p.precio, p.imagen,
               c.nombre, co.nombre
        FROM productos p
        JOIN categorias c ON p.id_categoria = c.id_categoria
        JOIN companias co ON p.id_compania  = co.id_compania
        WHERE 1=1
    """
    params = []

    if busqueda:
        sql += " AND p.nombre LIKE %s"
        params.append(f"%{busqueda}%")
    if categoria:
        sql += " AND c.nombre = %s"
        params.append(categoria)
    if marca:
        sql += " AND co.nombre = %s"
        params.append(marca)

    sql += " ORDER BY p.id_producto DESC LIMIT %s"
    params.append(limite)

    try:
        cursor = database.connection.cursor()
        cursor.execute(sql, tuple(params))
        filas = cursor.fetchall()
        cursor.close()
    except Exception as e:
        # Por ejemplo, si todavía no se crearon las tablas
        print(f"Error al consultar productos: {e}")
        return []

    return [
        {"id": f[0], "nombre": f[1], "precio": f[2], "imagen": f[3],
         "categoria": f[4], "compania": f[5]}
        for f in filas
    ]


# Rutas
@app.route("/")  # Route principal
def index():
    # El saludo solo aparece una vez por sesión
    if not session.get("bienvenida"):
        flash("Bienvenido!!, espero que encuentres lo que necesites :D", "info")
        session["bienvenida"] = True

    categoria = request.args.get("categoria")
    marca = request.args.get("marca")
    productos = listar_productos(categoria=categoria, marca=marca)
    return render_template("index.html", productos=productos, categoria=categoria, marca=marca)


@app.route("/buscar")
def buscar():
    q = request.args.get("q", "").strip()
    productos = listar_productos(busqueda=q) if q else []
    return render_template("index.html", productos=productos, categoria=None, marca=None)


class Registro(FlaskForm):

    rNombre = StringField("Nombre", validators=[Length(min=3, max=50, message="Ingrese un nombre valido")])
    rApellidos = StringField("Apellidos", validators=[InputRequired(), Length(min=1, max=150)])
    rCorreo = StringField("Correo", validators=[InputRequired(), Email()])
    rPass = PasswordField("Contraseña", validators=[DataRequired(message="Este campo es obligatorio"), Length(min=8, message="La contraseña debe tener al menos 8 caracteres")])
    rConfirmar = PasswordField("Confirmar Contraseña", validators=[DataRequired(message="Este campo es obligatorio"), EqualTo("rPass", message="Las contraseñas no coinciden")])
    rTYC = BooleanField("Aceptar Términos y Condiciones", validators=[DataRequired()])
    rSubmit = SubmitField("Registrarse")


# ruta de registro
@app.route("/formulario", methods=['GET', 'POST'])
def registro():
    form = Registro()
    if form.validate_on_submit():
        inNombre = form.rNombre.data
        inApellidos = form.rApellidos.data
        inCorreo = form.rCorreo.data
        inPass = form.rPass.data

        cursor = database.connection.cursor()

        # Evita registrar dos veces el mismo correo
        cursor.execute("SELECT 1 FROM usuarios WHERE email_user = %s", (inCorreo,))
        if cursor.fetchone():
            cursor.close()
            flash("Ese correo ya está registrado", "warning")
            return render_template('formulario.html', form=form)

        password_hashed = generate_password_hash(inPass)
        sqlCreateUsuario = "INSERT INTO usuarios(Name_user, email_user, pass_user, Apellidos_user) VALUES(%s,%s,%s,%s)"
        cursor.execute(sqlCreateUsuario, (inNombre, inCorreo, password_hashed, inApellidos))
        database.connection.commit()
        cursor.close()

        flash("La cuenta ha sido registrada", "success")
        return redirect(url_for("login"))

    return render_template('formulario.html', form=form)


# Ruta de login
@app.route('/login', methods=['GET', 'POST'])
def login():
    msj = ""

    if request.method == 'POST':
        logUser = request.form.get('logUser')
        logPass = request.form.get('logPass')

        if logUser and logPass:
            Loginsql = "SELECT name_User, email_user, pass_user, rol FROM usuarios WHERE email_user = %s"
            loginCon = database.connection.cursor()
            loginCon.execute(Loginsql, (logUser,))
            reslogin = loginCon.fetchone()
            loginCon.close()

            if reslogin and check_password_hash(reslogin[2], logPass):
                session['nameUser'] = reslogin[0]
                session['emailUser'] = reslogin[1]
                session['rolUser'] = reslogin[3]   # solo para mostrar u ocultar botones
                flash("Bienvenido a la pagina", "success")
                return redirect(url_for('index'))

            flash("Los datos son incorrectos", "danger")
        else:
            flash("Ingrese los datos completos", "danger")

    return render_template('login.html', msj=msj)


@app.route('/logout')
def logout():
    session.clear()
    flash("Sesión cerrada", "info")
    return redirect(url_for('index'))


# Ruta de perfil
@app.route('/perfil')
@rol_requerido("cliente", "admin")
def perfil():
    # Solo se consultan los datos del usuario que tiene la sesión abierta
    cursor = database.connection.cursor()
    cursor.execute(
        "SELECT Name_user, Apellidos_user, email_user FROM usuarios WHERE email_user = %s",
        (session['emailUser'],)
    )
    fila = cursor.fetchone()
    cursor.close()

    # Si la cuenta ya no existe en la base de datos, se cierra la sesión
    if not fila:
        session.clear()
        flash("No se encontró tu cuenta", "danger")
        return redirect(url_for('login'))

    usuario = {"nombre": fila[0], "apellidos": fila[1], "correo": fila[2]}
    return render_template('perfil.html', usuario=usuario)


# =====================================================
# Panel de administración: productos (solo rol admin)
# =====================================================

def tipo_de_imagen(archivo):
    """Devuelve 'jpg', 'png' o 'webp' según el CONTENIDO real del archivo, o None.
    No se confía en el nombre ni en la extensión que manda el navegador."""
    cabecera = archivo.stream.read(12)
    archivo.stream.seek(0)
    if cabecera.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if cabecera.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if cabecera[:4] == b"RIFF" and cabecera[8:12] == b"WEBP":
        return "webp"
    return None


def carpeta_imagenes():
    carpeta = os.path.join(app.static_folder, "img")
    os.makedirs(carpeta, exist_ok=True)
    return carpeta


def guardar_imagen(archivo):
    """Guarda la imagen con un nombre aleatorio y devuelve ese nombre."""
    nombre = f"{uuid.uuid4().hex}.{tipo_de_imagen(archivo)}"
    archivo.save(os.path.join(carpeta_imagenes(), nombre))
    return nombre


def quitar_archivo(nombre):
    ruta = os.path.join(carpeta_imagenes(), os.path.basename(nombre))
    if os.path.isfile(ruta):
        os.remove(ruta)


def borrar_imagen_si_sobra(nombre):
    """Borra el archivo del disco solo si ningún producto lo sigue usando."""
    if not nombre:
        return
    cursor = database.connection.cursor()
    cursor.execute("SELECT COUNT(*) FROM productos WHERE imagen = %s", (nombre,))
    en_uso = cursor.fetchone()[0]
    cursor.close()
    if not en_uso:
        quitar_archivo(nombre)


def cargar_opciones():
    """Categorías y marcas para los <select> del formulario: listas de (id, nombre)."""
    categorias, companias = [], []
    try:
        cursor = database.connection.cursor()
        cursor.execute("SELECT id_categoria, nombre FROM categorias ORDER BY nombre")
        categorias = [(f[0], f[1]) for f in cursor.fetchall()]
        cursor.execute("SELECT id_compania, nombre FROM companias ORDER BY nombre")
        companias = [(f[0], f[1]) for f in cursor.fetchall()]
        cursor.close()
    except Exception as e:
        print(f"Error al cargar categorías y marcas: {e}")
    return categorias, companias


def a_entero(texto):
    try:
        return int(texto)
    except (TypeError, ValueError):
        return None


def validar_producto(form, categorias, companias):
    """Valida lo que escribió el admin. Devuelve (datos_limpios, lista_de_errores)."""
    errores = []
    nombre = form.get("nombre", "").strip()
    descripcion = form.get("descripcion", "").strip()

    if not 2 <= len(nombre) <= 120:
        errores.append("El nombre debe tener entre 2 y 120 caracteres.")
    if len(descripcion) > 2000:
        errores.append("La descripción es demasiado larga (máximo 2000 caracteres).")

    precio = None
    try:
        precio = Decimal(form.get("precio", "").strip())
        if not (Decimal("0") < precio < Decimal("1000000")):
            raise InvalidOperation
        precio = precio.quantize(Decimal("0.01"))
    except InvalidOperation:
        errores.append("El precio debe ser un número mayor a 0 (ejemplo: 599.00).")

    stock = a_entero(form.get("stock", "").strip())
    if stock is None or not 0 <= stock <= 100000:
        errores.append("El stock debe ser un número entero entre 0 y 100000.")

    id_categoria = a_entero(form.get("id_categoria"))
    if id_categoria not in {c[0] for c in categorias}:
        errores.append("Elige una categoría válida.")

    id_compania = a_entero(form.get("id_compania"))
    if id_compania not in {c[0] for c in companias}:
        errores.append("Elige una marca válida.")

    datos = {
        "nombre": nombre,
        "descripcion": descripcion or None,
        "precio": precio,
        "stock": stock,
        "id_categoria": id_categoria,
        "id_compania": id_compania,
    }
    return datos, errores


@app.route('/admin')
@rol_requerido("admin")
def admin():
    productos = []
    try:
        cursor = database.connection.cursor()
        cursor.execute("""
            SELECT p.id_producto, p.nombre, c.nombre, co.nombre, p.precio, p.stock, p.imagen
            FROM productos p
            JOIN categorias c ON p.id_categoria = c.id_categoria
            JOIN companias co ON p.id_compania  = co.id_compania
            ORDER BY p.id_producto
        """)
        for f in cursor.fetchall():
            productos.append({"id": f[0], "nombre": f[1], "categoria": f[2],
                              "compania": f[3], "precio": f[4], "stock": f[5],
                              "imagen": f[6]})
        cursor.close()
    except Exception as e:
        print(f"Error al consultar productos (admin): {e}")
    return render_template('admin.html', productos=productos)


@app.route('/admin/producto/nuevo', methods=['GET', 'POST'])
@rol_requerido("admin")
def producto_nuevo():
    categorias, companias = cargar_opciones()
    errores, valores = [], {}

    if request.method == 'POST':
        valores = request.form.to_dict()
        datos, errores = validar_producto(request.form, categorias, companias)

        archivo = request.files.get("imagen")
        hay_imagen = bool(archivo and archivo.filename)
        if hay_imagen and tipo_de_imagen(archivo) is None:
            errores.append("La imagen debe ser JPG, PNG o WEBP.")

        if not errores:
            nombre_imagen = guardar_imagen(archivo) if hay_imagen else None
            try:
                cursor = database.connection.cursor()
                cursor.execute(
                    "INSERT INTO productos (nombre, descripcion, precio, imagen, stock, id_categoria, id_compania) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (datos["nombre"], datos["descripcion"], datos["precio"], nombre_imagen,
                     datos["stock"], datos["id_categoria"], datos["id_compania"])
                )
                database.connection.commit()
                cursor.close()
            except Exception as e:
                print(f"Error al insertar producto: {e}")
                if nombre_imagen:
                    quitar_archivo(nombre_imagen)   # no dejar archivos huérfanos
                errores.append("No se pudo guardar el producto. Revisa la terminal.")
            else:
                flash("Producto agregado", "success")
                return redirect(url_for('admin'))

    return render_template('producto_form.html', categorias=categorias, companias=companias,
                           errores=errores, valores=valores, producto_id=None, imagen_actual=None)


@app.route('/admin/producto/<int:id_producto>/editar', methods=['GET', 'POST'])
@rol_requerido("admin")
def producto_editar(id_producto):
    cursor = database.connection.cursor()
    cursor.execute(
        "SELECT nombre, descripcion, precio, imagen, stock, id_categoria, id_compania "
        "FROM productos WHERE id_producto = %s", (id_producto,))
    fila = cursor.fetchone()
    cursor.close()
    if not fila:
        abort(404)

    imagen_actual = fila[3]
    categorias, companias = cargar_opciones()
    errores = []
    valores = {"nombre": fila[0], "descripcion": fila[1] or "", "precio": str(fila[2]),
               "stock": str(fila[4]), "id_categoria": str(fila[5]), "id_compania": str(fila[6])}

    if request.method == 'POST':
        valores = request.form.to_dict()
        datos, errores = validar_producto(request.form, categorias, companias)

        archivo = request.files.get("imagen")
        hay_imagen = bool(archivo and archivo.filename)
        if hay_imagen and tipo_de_imagen(archivo) is None:
            errores.append("La imagen debe ser JPG, PNG o WEBP.")

        if not errores:
            nombre_imagen = guardar_imagen(archivo) if hay_imagen else None
            try:
                cursor = database.connection.cursor()
                cursor.execute(
                    "UPDATE productos SET nombre = %s, descripcion = %s, precio = %s, imagen = %s, "
                    "stock = %s, id_categoria = %s, id_compania = %s WHERE id_producto = %s",
                    (datos["nombre"], datos["descripcion"], datos["precio"],
                     nombre_imagen or imagen_actual, datos["stock"],
                     datos["id_categoria"], datos["id_compania"], id_producto)
                )
                database.connection.commit()
                cursor.close()
            except Exception as e:
                print(f"Error al actualizar producto: {e}")
                if nombre_imagen:
                    quitar_archivo(nombre_imagen)
                errores.append("No se pudo guardar el producto. Revisa la terminal.")
            else:
                if nombre_imagen:
                    borrar_imagen_si_sobra(imagen_actual)   # la foto anterior ya no se usa
                flash("Producto actualizado", "success")
                return redirect(url_for('admin'))

    return render_template('producto_form.html', categorias=categorias, companias=companias,
                           errores=errores, valores=valores, producto_id=id_producto,
                           imagen_actual=imagen_actual)


@app.route('/admin/producto/<int:id_producto>/borrar', methods=['POST'])
@rol_requerido("admin")
def producto_borrar(id_producto):
    cursor = database.connection.cursor()
    cursor.execute("SELECT imagen FROM productos WHERE id_producto = %s", (id_producto,))
    fila = cursor.fetchone()
    if not fila:
        cursor.close()
        abort(404)
    try:
        cursor.execute("DELETE FROM productos WHERE id_producto = %s", (id_producto,))
        database.connection.commit()
    except Exception as e:
        print(f"Error al borrar producto: {e}")
        database.connection.rollback()
        flash("No se pudo borrar el producto", "danger")
        return redirect(url_for('admin'))
    finally:
        cursor.close()

    borrar_imagen_si_sobra(fila[0])
    flash("Producto eliminado", "success")
    return redirect(url_for('admin'))


# Ruta inventario (pendiente)


if __name__ == "__main__":
    # 127.0.0.1 = solo tu computadora. Cambia a "0.0.0.0" solo si quieres probar desde el celular en tu red.
    app.run(host="127.0.0.1", port=8080, debug=True)
