// Carrito de PixelMarket. Es solo interfaz: no guarda ventas ni toca la base de datos.
// El carrito se guarda en el navegador (localStorage), así no se pierde al cambiar de página.
(function (raiz) {
    "use strict";

    const CLAVE = "pixelmarket_carrito";

    // ======================= LÓGICA (no toca la pantalla) =======================
    // Los precios se manejan en CENTAVOS (enteros) para evitar errores de decimales.
    function crearCarrito(almacen) {
        let items = leer();

        function leer() {
            try {
                const datos = JSON.parse(almacen.getItem(CLAVE));
                if (!Array.isArray(datos)) return [];
                // Se descarta cualquier cosa rara que alguien haya escrito en el almacenamiento
                return datos.filter(i => i && typeof i.id === "string" && typeof i.nombre === "string" &&
                    Number.isInteger(i.centavos) && i.centavos >= 0 &&
                    Number.isInteger(i.cantidad) && i.cantidad > 0 && i.cantidad <= 99);
            } catch (error) {
                return [];
            }
        }

        function guardar() {
            try { almacen.setItem(CLAVE, JSON.stringify(items)); } catch (error) { /* sin almacenamiento: sigue en memoria */ }
        }

        return {
            lista: () => items.map(i => ({ ...i })),
            cantidadTotal: () => items.reduce((n, i) => n + i.cantidad, 0),
            total: () => items.reduce((t, i) => t + i.centavos * i.cantidad, 0),

            agregar(id, nombre, centavos) {
                const existente = items.find(i => i.id === id);
                if (existente) {
                    existente.cantidad = Math.min(existente.cantidad + 1, 99);
                } else {
                    items.push({ id, nombre, centavos, cantidad: 1 });
                }
                guardar();
            },
            cambiar(id, delta) {
                const item = items.find(i => i.id === id);
                if (!item) return;
                item.cantidad = Math.min(item.cantidad + delta, 99);
                if (item.cantidad <= 0) items = items.filter(i => i.id !== id);
                guardar();
            },
            quitar(id) {
                items = items.filter(i => i.id !== id);
                guardar();
            },
            vaciar() {
                items = [];
                guardar();
            },
        };
    }

    raiz.crearCarrito = crearCarrito;
    if (typeof document === "undefined") return;   // (en las pruebas con Node no hay pantalla)

    // ============================== PANTALLA ==============================
    let almacen;
    try {
        almacen = window.localStorage;
        almacen.getItem(CLAVE);
    } catch (error) {
        almacen = { getItem: () => null, setItem: () => {} };   // navegador sin almacenamiento
    }
    const carrito = crearCarrito(almacen);

    const el = {
        contador: document.getElementById("carrito-contador"),
        lineas: document.getElementById("carrito-lineas"),
        total: document.getElementById("carrito-total"),
        pagar: document.getElementById("carrito-pagar"),
        vaciar: document.getElementById("carrito-vaciar"),
        mensaje: document.getElementById("carrito-mensaje"),
    };
    if (Object.values(el).some(nodo => !nodo)) {
        console.warn("Carrito: no se encontró el panel del carrito en la página. ¿Reemplazaste Plantilla.html por la nueva?");
        return;
    }

    const dinero = centavos =>
        (centavos / 100).toLocaleString("es-MX", { style: "currency", currency: "MXN" });

    function crear(etiqueta, clase, texto) {
        const nodo = document.createElement(etiqueta);
        if (clase) nodo.className = clase;
        if (texto !== undefined) nodo.textContent = texto;   // textContent: nunca interpreta HTML
        return nodo;
    }

    function render() {
        el.lineas.replaceChildren();
        const lista = carrito.lista();

        if (!lista.length) {
            el.lineas.append(crear("p", "text-secondary", "Tu carrito está vacío."));
        }
        for (const item of lista) {
            const fila = crear("div", "carrito-linea");

            const info = crear("div", "carrito-info");
            info.append(crear("span", "", item.nombre), crear("small", "", dinero(item.centavos) + " c/u"));

            const menos = crear("button", "btn btn-sm btn-outline-secondary", "−");
            const mas = crear("button", "btn btn-sm btn-outline-secondary", "+");
            const quitar = crear("button", "btn btn-sm btn-outline-danger", "✕");
            for (const b of [menos, mas, quitar]) b.type = "button";
            menos.addEventListener("click", () => { carrito.cambiar(item.id, -1); render(); });
            mas.addEventListener("click", () => { carrito.cambiar(item.id, +1); render(); });
            quitar.addEventListener("click", () => { carrito.quitar(item.id); render(); });

            const controles = crear("div", "carrito-controles");
            controles.append(menos, crear("span", "carrito-cantidad", String(item.cantidad)), mas, quitar);

            fila.append(info, controles, crear("strong", "carrito-subtotal", dinero(item.centavos * item.cantidad)));
            el.lineas.append(fila);
        }

        el.total.textContent = dinero(carrito.total());
        el.contador.textContent = String(carrito.cantidadTotal());
        el.pagar.disabled = lista.length === 0;
    }

    function ocultarMensaje() { el.mensaje.hidden = true; }

    // Botones "Agregar al carrito" de la tienda (un solo listener para todos)
    document.addEventListener("click", evento => {
        const boton = evento.target.closest(".btn-agregar");
        if (!boton) return;

        // Acepta "999.00" y también "999,00"
        const centavos = Math.round(parseFloat(String(boton.dataset.precio).replace(",", ".")) * 100);
        if (!boton.dataset.id || Number.isNaN(centavos)) {
            console.warn("Carrito: el botón no tiene data-id o data-precio. ¿Actualizaste el HTML que dibuja los productos?");
            return;
        }

        carrito.agregar(boton.dataset.id, boton.dataset.nombre || "Producto", centavos);
        ocultarMensaje();
        render();

        const textoOriginal = boton.textContent;       // pequeño aviso en el botón
        boton.textContent = "¡Agregado!";
        boton.disabled = true;
        setTimeout(() => { boton.textContent = textoOriginal; boton.disabled = false; }, 700);
    });

    el.pagar.addEventListener("click", () => {
        const total = carrito.total();
        const articulos = carrito.cantidadTotal();
        carrito.vaciar();
        render();
        el.mensaje.className = "alert alert-success";
        el.mensaje.textContent = "¡Gracias por tu compra! Total pagado: " + dinero(total) +
            " (" + articulos + (articulos === 1 ? " artículo" : " artículos") + "). Es una simulación: no se cobró nada.";
        el.mensaje.hidden = false;
    });

    el.vaciar.addEventListener("click", () => {
        carrito.vaciar();
        ocultarMensaje();
        render();
    });

    render();
})(typeof window !== "undefined" ? window : module.exports);
