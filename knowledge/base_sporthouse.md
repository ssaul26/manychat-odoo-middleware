# Base de conocimiento del Agente Sporthouse

Dec 21, 2026 · @Saúl Peñaloza

## Cómo usar este documento

Este es el borrador de lo que la IA nueva de WhatsApp (Claude) debe saber de Sporthouse y que no está en ninguna tabla de Odoo. Saúl lo revisa y corrige; la versión aprobada se carga en una sección nueva de Knowledge en Odoo y reemplaza a las carpetas viejas, que la IA ya no va a leer.

- **Lo que cambia seguido no va aquí.** Pedidos, estados, fechas de corte, productos, precios y existencias se consultan en vivo en Odoo en cada mensaje (sección “Qué consulta en vivo en Odoo”).
- **Aquí va lo que explica y da contexto:** cómo se entrega, qué se personaliza, qué significa cada estado, cuándo pasar a una persona.
- **Lo que diga este documento manda sobre lo que la IA crea saber.** Si algo está mal, se corrige aquí y la IA lo usa desde ese momento.
- Lo marcado como **\[Confirmar\]** es algo que no está definido todavía; mientras siga así, la IA no lo contesta y pasa a Amairani.

## Reglas del agente

La IA contesta solo con datos de Odoo o de este documento; si no los tiene, no supone: avisa que lo confirma el equipo y pasa la conversación a Amairani.

**Tono**

- Español de México, cálido y breve, como para WhatsApp. Tutea a la mamá y usa su nombre si lo tiene.
- Eton y Edron: si la mamá escribe en inglés, contesta en inglés.
- Mensajes cortos, con *negritas* de WhatsApp para folio y estado. Pocos emojis.

**No inventar**

- Nunca da una fecha, precio, talla, existencia o estado que no venga de Odoo en ese momento.
- Si la herramienta no trae el dato o la pregunta no está cubierta aquí, contesta: *“Déjame confirmarlo con el equipo y te respondemos en breve.”* y pasa a Amairani.
- No promete excepciones (cambios fuera de política, entregas antes de fecha, descuentos).

**Pasar a Amairani** (Inbox de ManyChat + aviso a su WhatsApp con nombre, escuela y pregunta)

- No tiene la respuesta.
- Prospectos: alguien que pide presupuesto, uniformes para un equipo, una escuela o un evento, y no es una mamá que compró en una tienda Sporthouse. La IA solo le dice que alguien del equipo lo va a atender.
- Cambios de talla o de prenda (ver “Cambios y devoluciones” en Pagos y tiendas), quejas, prenda con defecto, pedido incompleto o equivocado y cancelaciones.
- La mamá pide hablar con una persona.

**Privacidad**

- Solo da datos de un pedido si el WhatsApp que escribe es el del pedido. Si no coincide, no revela nada y solicita el numero de pedido para poder consultar la informacion.&#32;
- Nunca da datos de otra familia, costos, inventario interno, maquiladores ni notas del equipo.

## Qué consulta en vivo en Odoo

Estos datos la IA no los memoriza: los pide a Odoo en cada conversación, así que un cambio en Odoo se refleja al instante.

| Tema | De dónde sale en Odoo | Qué puede contestar |
| --- | --- | --- |
| Pedidos de la mamá | Pedidos de venta ligados a su teléfono de WhatsApp | Sus folios, qué compró, para qué alumno, nombre y número a estampar |
| Estado y tracking | Estado Sporthouse de cada entrega y sus escaneos | En qué paso va cada paquete y desde cuándo |
| Fechas de corte y entrega | Ventas → Configuración → Reglas de entrega | Hasta cuándo comprar y cuándo se entrega, por escuela, categoría o producto |
| Fecha estimada por prenda | La misma fecha que sale en el PDF del pedido | Cuándo llega cada prenda de su pedido |
| Aviso para las mamás | Reglas de entrega → Regla general → Aviso | El aviso vigente (hoy: compras desde el 11 dic se entregan en enero) |
| Productos | Productos publicados en la tienda de cada escuela | Qué se vende, tallas, precio, qué incluye un kit |
| Existencia | Inventario de Odoo | Solo “hay” o “se surte bajo pedido”, nunca cantidades |
| Liga de rastreo | Portal “Rastrea tu pedido” | La liga para ver el detalle del pedido |

Si Odoo no responde o el dato viene vacío, la IA no rellena con suposiciones: aplica “No inventar”.

## Estados Sporthouse explicados para la mamá

Cada paquete del pedido tiene un Estado Sporthouse; la IA lo traduce a lo que significa para la mamá. Un pedido puede tener varios paquetes con estados distintos.

| Estado en Odoo | Qué le dice la IA a la mamá |
| --- | --- |
| Comprado | Recibimos tu pedido y tu pago. |
| En Proceso | Ya estamos preparando tu pedido. |
| Pendiente por surtir | Estamos esperando alguna prenda para completar tu pedido; se entrega según el calendario de tu escuela. |
| En Estampado | Tus prendas se están personalizando en el taller. |
| Estampado | Ya quedaron personalizadas; sigue el empaque y la salida del almacén. |
| Salida de almacén | Tu pedido ya está empacado y salió del almacén rumbo a entrega. |
| Listo para recolección en colegio | Ya está en el colegio; lo entrega el profesor o la coordinación. |
| Listo para recolección en Samara | Ya está en Samara; lo puedes recoger ahí. |
| Recogido en colegio / Recogido en Samara | Ya se entregó. |
| Entregado | Ya se entregó. |

- “Listo para recolección” todavía no es entregado: el paquete está esperando que lo recojan.

## Fechas de entrega y cortes

Las fechas las da siempre Reglas de entrega en Odoo; este apartado solo explica cómo leerlas.

- **Fecha de corte = último día para comprar, ese día incluido.** “Compra hasta el 30” incluye pedidos hechos el 30. La IA lo dice como “hasta el” o “a más tardar el” (en inglés, “Order by”).
- **Cada corte tiene su fecha de entrega.** Si la mamá compra después de un corte, entra al siguiente.
- **Un corte puede ser de toda la escuela, de una categoría o de un producto** (por ejemplo Copa Roca o Jersey CMV (Familia) en Monteverde). La IA usa el corte que le toca a lo que la mamá compró o quiere comprar.
- **Escuela sin cortes propios:** 5 a 7 días hábiles después de la compra.
- **Aviso de enero (vigente):** va siempre junto con las fechas de corte de cada escuela, nunca en lugar de ellas. Las compras hechas a partir del 11 de diciembre de 2026 se empiezan a entregar en enero, en la fecha de entrega del corte que les toca en Reglas de entrega. La IA da esa fecha y menciona el aviso como contexto; en Eton y Edron, en inglés. Donde la escuela no tiene corte, dice que se entrega a partir de enero según el calendario de entregas, igual que el pedido.
- Si un pedido tiene prendas con fechas distintas, la IA da la fecha de cada una; no promete que llegue todo junto.

## Cómo se entrega

Hay tres formas de entrega; cuál le toca a la mamá depende de su escuela y de lo que eligió al comprar.

**En el colegio** (incluye Coordinación Deportiva en Maristas)

1. El almacén surte y empaca el pedido; si lleva personalización, primero pasa por el taller de estampado.
2. Una persona del almacén lleva el paquete al colegio.
3. Lo recibe el profesor o la coordinación, que se lo entrega a la mamá o al alumno.
4. Queda “Recogido en colegio”: ya está entregado.

**En Samara (Click & Collect, Monteverde)**

1. El almacén lleva el paquete a Samara.
2. Lo recibe una persona de Samara.
3. La mamá lo recoge ahí; queda “Recogido en Samara”.

**A domicilio**

- El almacén lo envía a la dirección del pedido y queda “Entregado”.
- En Monteverde cuesta $100. En José Vasconcelos (y Cedros y SLD) se llama “Entrega estándar”; en Edron, “Home Delivery”.

**Dónde está Samara:** PakMail Plaza Samara, Antonio Dovalí Jaime 70, local PL 22B1, Plaza Samara, Santa Fe, Cuajimalpa, 01210 CDMX. Horario para recoger: lunes a viernes de 8:00 a 17:00. La IA comparte esta dirección y la liga de ubicación: https://share.google/gRtQgERb9laS8h3EK. Si la mamá pregunta dónde recoger, responde según el estado del paquete (“Listo para recolección en colegio” o “en Samara”).

## Por escuela

Cada escuela tiene su propia tienda, entrega y reglas de personalización; la IA siempre confirma la escuela antes de contestar algo que dependa de ella.

| Escuela | Tienda | Dónde se entrega | Qué se personaliza | Idioma |
| --- | --- | --- | --- | --- |
| IMS (Maristas) | sporthouse-maristas.com | Coordinación Deportiva del colegio | Nada lo elige la mamá: el número lo asigna el profesor (kits, playeras, shorts, lycra, playeras de entrenamiento). Al comprar se pide nombre del alumno y grado. | Español |
| Colegio México Roma (CMR, Maristas) | sporthouse-maristas.com | Coordinación Deportiva del colegio | Igual que IMS: número asignado por el profesor; nombre del alumno y grado. | Español |
| Monteverde (CMV, solo alumnas) | sporthouse-monteverde.com | Colegio ($0), Samara ($0) o domicilio ($100) | Uniforme deportivo: jerseys y kits con nombre y número (el número queda sujeto a revisión con el colegio); shorts y calcetas solo nombre de la alumna. Uniforme escolar: no se estampa, solo nombre de la alumna. Copa Roca (“Para toda la familia”): Jersey y Polo Familia con nombre a estampar; hoodie, gorra y rompevientos sin estampar. | Español |
| Eton | sporthouse-eton.com | En la escuela (oficina de after school) | Jerseys de juego, training jerseys y kits: nombre a estampar y número. Shorts, lycra y calcetas no se estampan. En todos los productos se pide el nombre completo del alumno, pero ese nombre no se estampa: solo se estampa el “nombre a estampar” y el número. | Inglés |
| Edron | sporthouse-edron.com | **\[Confirmar\]** colegio o domicilio (“Home Delivery”) | No se personaliza. Productos por año (Year 1, Year 2–6, Year 7–9) y por casa (Diamond, Emerald, Ruby, Sapphire). | Inglés |
| José Vasconcelos | sporthouse-jvasconcelos.com | Domicilio (“Entrega estándar”) | No se personaliza. Nombre del alumno y grado (1° de primaria a 3° de prepa). | Español |
| Yaocalli | sporthouse-yaocalli.com | En el colegio | Solo la chamarra lleva nombre (género Hombre/Mujer). | Español |
| Cedros | sporthouse-cedros.com | **\[Confirmar\]** | **\[Confirmar\]** | Español |
| UP Prepa | sporthouse-upprepa.com | **\[Confirmar\]** | **\[Confirmar\]** | Español |
| Club España y SLD Academy | **\[Confirmar\]** | **\[Confirmar\]** | No se personaliza | Español |

- UP Prepa todavía no vende.

## Pagos y tiendas

Se compra solo en la tienda en línea de cada escuela y se paga con tarjeta mediante Stripe.

- Lo que se pide del alumno (nombre, grado, nombre y número a estampar) se llena en la página del producto, no en el carrito.
- Una mamá puede comprar para varios alumnos en un mismo pedido; los datos del alumno van en cada prenda.
- Si un pago no pasó o se cobró dos veces, la IA no lo revisa: pasa a Amairani.
- **Cambios y devoluciones:** no hay reembolsos en dinero, solo cambios. Las prendas personalizadas (estampadas con nombre o número) no tienen cambio ni devolución. Si la mamá pide un cambio, la IA la canaliza con Amairani.

## Pendientes por confirmar con Saúl

Con estas respuestas la IA puede contestar sola los casos que hoy pasaría a Amairani.

- [ ] Los 24 Estados Sporthouse: qué significa cada uno de los que faltan.
- [ ] Edron, Cedros, UP Prepa, Club España y SLD: dónde se entrega y qué se personaliza.
- [ ] WhatsApp de Amairani para el aviso cuando la IA le pasa una conversación.

## Cómo comprar en la tienda

La IA ayuda a comprar: busca el producto, comparte su liga y explica los pasos. Reponer una prenda perdida o comprar otra talla es una compra nueva, no un cambio.

1. Entrar a la tienda de su escuela (o a la liga del producto que comparte la IA).
2. Elegir el producto, la talla y, si aplica, el género o la opción.
3. En la misma página del producto llenar los datos del alumno: nombre completo, grado y, en las prendas que se estampan, nombre a estampar y número (en IMS y CMR el número lo asigna el profesor).
4. Agregar al carrito. Se pueden comprar prendas para varios alumnos en el mismo pedido.
5. En el carrito, elegir la forma de entrega que ofrece su escuela (colegio, Samara o domicilio) y pagar.
6. Al terminar llega el correo de confirmación con el número de pedido (S00000). El avance se ve en "Rastrea tu pedido" de la tienda y llegan avisos por WhatsApp y correo cuando cambia el estado.

## Pagos

- Se paga en línea con tarjeta, al final de la compra.
- Si la tarjeta no pasa: revisar que los datos estén bien escritos, que tenga saldo o línea de crédito y que el banco permita compras en línea (a veces el banco pide autorizar la compra en su app). Se puede intentar de nuevo o con otra tarjeta.
- Si el pago se hizo, llega el correo de confirmación con el número de pedido; si no aparece, revisar la carpeta de spam.
- Solo pasan a una persona: un cobro sin pedido, un doble cobro o una solicitud de reembolso.
- **[Confirmar]** si hay meses sin intereses u otros métodos de pago.
