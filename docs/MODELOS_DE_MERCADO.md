# Modelos de mercado: local, europeo e importación

Código, en `backend/app/engines/`: `valuation.py`, `price_model.py`, `import_costs.py`, `registration_taxes.py`,
`resale_costs.py` y `repairs.py`.
El resultado se guarda en `listings.market_analysis`.

## Qué calcula

1. **Modelo local, uno por país.** Valor del coche según anuncios comparables de
   ese país.
2. **Modelo europeo.** Usa todos los países y da a cada uno el mismo peso, para
   que el que más anuncios tiene no domine. Exige al menos dos países.
3. **Países más baratos.** Ordena los modelos locales de menor a mayor valor.
4. **Importación.** Para cada destino: venta estimada menos compra, transporte,
   impuesto, inspección y gestión.

## Cómo se calcula el valor

**Con 30 anuncios o más del modelo** (`price_model.py`), el precio se aprende de todos ellos a
la vez, los de todos los países. Es una regresión por procesos gaussianos: cada coche pesa
según lo que se parece al valorado en año y mes de matriculación, kilómetros, potencia,
versión, combustible, cambio, vendedor, nota de las fotos y ficha técnica del portal
(generación, carrocería, motor y acabado). Así España aprovecha lo que se aprende fuera, y al
revés: solo pone de su parte su nivel de precios.

- Cada valor lleva su **error esperado**. Por encima del 17 % no se enseña; con el 9 % o menos
  la confianza es alta; para dar precio de venta y margen no puede pasar del 13 %. Además hacen
  falta 3 comparables entre todos los países, y 8 para la venta.
- El **precio de venta** es siempre el de un profesional, aunque el coche sea de un particular:
  piden cerca de un 6,5 % menos y quien importa vende con IVA y garantía.
- Nunca cuenta el propio anuncio ni sus copias. Los precios absurdos apenas pesan.
- Los pesos (`KERNEL`) se ajustaron el 27 de diciembre de 2026 con diez modelos y se
  comprobaron con los demás. Para añadir un modelo nuevo no hay que tocar nada.

Error al ocultar cada anuncio y valorarlo con los demás, en modelos que **no** se usaron para
ajustar. «Fallo grande»: más de un 20 %.

| Coches | Motor anterior: mediano / fallo grande | Actual: mediano / fallo grande |
| --- | --- | --- |
| España, 3.178 de la base | 6,1 % / 8,4 % | 5,4 % / 5,5 % |
| Otros países, 969 de la base | 8,3 % / 16,5 % | 6,9 % / 8,2 % |
| España, 425 recién descargados | 7,4 % / 12,2 % | 6,8 % / 8,0 % |
| Otros países, 671 recién descargados | 8,0 % / 12,7 % | 6,4 % / 6,7 % |

Son los coches a los que dan valor los dos motores. Entre los que reciben precio de venta en
España, los fallos grandes bajan del 7,2 % al 3,8 %. A cambio, uno de cada seis se queda sin él
porque el error esperado es alto. Los recién descargados (C 220, Serie 5, Clase E) no tenían
fotos analizadas ni descripción leída.

Probado y descartado, porque no mejoraba con coches no vistos: el equipamiento de la ficha, el
número de dueños, el libro de mantenimiento y la tracción. Lo que peor se valora son los
coches de más de 12 años, los clásicos y los modificados.

**Con menos de 30 anuncios** se ajustan los comparables uno a uno, como sigue.

Un comparable es del mismo modelo y combustible, con año y potencia parecidos.
Su precio se lleva al año, kilometraje, potencia y nota de fotos del coche valorado. Hacen
falta al menos 3; con 5 o más muy parecidos la confianza es alta. Sin ellos no
se da valor.

Pesan más los comparables cuya versión se escribe parecida, sobre todo si comparten palabras
poco comunes en ese modelo. Así un acabado básico no se valora con los caros, ni una
generación con la siguiente, sin listas escritas a mano. 
Un anuncio sin año ni kilómetros es de un coche a estrenar, todavía sin matrícula: cuenta como
del año en que se ve. Antes tomaba el año del vehículo emparejado y se valoraba un 22 % de menos.

Los portales mezclan híbridos ligeros y enchufables. `scrapers/base/fuel.py` separa los
enchufables por su nombre comercial («TFSI-e», «xDrive30e», «Recharge»...). Se probó a deducir
el combustible de los anuncios parecidos y se equivocaba: tomaba algún 1.4 TSI por diésel.

Son precios de anuncio. No equivalen a precios de venta cerrada.

## Extras

Cada ficha de AutoScout24 que se lee guarda sus extras (`equipment`, códigos del portal) y la
tapicería (`upholstery`) en `raw_data`. **Todavía no cambian ningún precio.** Cuando haya
suficientes, hay que medir si reducen el fallo y solo entonces usarlos. No se vuelven a pedir
fichas ya leídas.

## Margen de la compraventa

El objetivo es comprar en Europa o en España y vender en España. Toda la
aplicación (orden, filtros, tarjetas y avisos) usa la misma cuenta,
`Listing.net_margin`:

    margen bruto = venta estimada en España - compra - importación
    margen neto  = margen bruto - impuestos del comprador - puesta a punto - garantía - venta

- **Oportunidad**: margen neto de al menos `MIN_NET_MARGIN` (500 € por defecto) y nada
  sospechoso en el anuncio.
- **Impuestos**: dependen de quién compra (ver «Perfil de comprador»). Un profesional en
  régimen de bienes usados (REBU, Ley 37/1992, arts. 135 a 139) lleva el 21 % incluido
  en la diferencia entre venta y compra; transporte y trámites no la reducen.
- **Puesta a punto (250 €), reserva de garantía (350 €) y anuncios y cambio de titular
  (150 €)**: importes orientativos, sin medir. Hay que ajustarlos en `resale_costs.py` con
  gastos reales.
- Medido el 27 de diciembre de 2026 con 2.345 anuncios activos: 316 tenían margen bruto
  positivo; 146 de ellos no llegan a 500 € netos. En los 316, el gasto mediano de reventa es
  de 1.081 €.

- La venta es **prudente**: al valor se le resta un error esperado entero, y queda un precio
  que mejora a cuatro de cada cinco coches parecidos en España, con las reparaciones
  descontadas. Solo es oportunidad si aun así deja dinero. Exige un error esperado del 13 % o
  menos; en los modelos con menos de 30 anuncios, 8 comparables (`MIN_SALE_COMPARABLES`), 4 de ellos muy parecidos en año y potencia, y que la mitad
  central de sus precios, ya ajustados, no ocupe más del 25 % del valor. Si no, no hay margen.
- Cuánto restar se midió el 28 de diciembre de 2026 con 5.369 coches de profesionales en España
  y otros 812 recién descargados, ocultando cada uno. Se simula comprarlos fuera a un precio al
  azar, suponiendo que la mitad de lo que el motor no ve del coche también abarata la compra:

  | Errores restados | Pierden dinero (base / descargados) | Oportunidades simuladas que quedan |
  | --- | --- | --- |
  | 0,45 (antes) | 18 % / 21 % | 100 % |
  | **1 (ahora)** | 13 % / 16 % | unas 60 de cada 100 |
  | 2 | 8 % / 12 % | unas 25 de cada 100 |

  Con los 11.695 anuncios activos de ese día, el cambio (y la regla de precio sospechoso)
  deja 143 oportunidades de 310. Es una simulación contra precios de anuncio: sin ventas cerradas no se sabe la cifra real.
- El tope del error esperado subió del 11 % al 13 % el 1 de enero de 2027 para valorar más
  coches importados, que suelen ser más viejos y con más kilómetros. Medido con 15.196 anuncios
  de profesionales en España, ocultando cada uno, y la misma simulación de compra fuera:

  | Error esperado | Anuncios | Fallo mediano | Fallo > 20 % | Oportunidades que pierden |
  | --- | --- | --- | --- | --- |
  | hasta 9 % | 10.186 | 3,8 % | 2,3 % | 2,4 % |
  | 9 a 11 % | 2.023 | 5,8 % | 4,3 % | 3,0 % |
  | **11 a 13 %** | 1.221 | 6,0 % | 6,1 % | 3,5 % |
  | 13 a 15 % | 624 | 7,5 % | 10,3 % | 7,5 % |
  | 15 a 17 % | 359 | 9,0 % | 18,4 % | 9,8 % |

  Con 28.163 anuncios, los extranjeros con precio de venta en España pasan de 3.262 a 5.855
  (de 33 % a 60 %) y sus oportunidades de 68 a 114, sin perder ninguna de las anteriores.
  Es una prueba con coches de España: no hay ventas cerradas para comprobarlo en importados.
- Motivo de no usar el valor medio (diciembre de 2026, 386 Audi A3 españoles): con menos de 8 comparables
  y la mediana, el margen anunciado era casi el doble del real. Al ordenar por
  margen suben los coches más sobrevalorados, no los mejores.
- Para reunir comparables, `scrape.autoscout24_spain` busca a fondo en España
  (40 páginas, 5 modelos por turno, 5 s entre páginas) y guarda un anuncio por
  coche. Empieza por los modelos que llevan más tiempo sin buscarse y tienen menos coches. Aparte busca los años con menos de 30 coches, empezando por los más anunciados
  fuera. Un 403 detiene la búsqueda.
- Por qué más coches: valorando los mismos 1.081 coches con el 10 %, el 35 % y el 100 % de
  los anuncios, el error mediano es del 6,4 %, 5,4 % y 5,0 %, y los que consiguen precio de
  venta pasan del 45 % al 85 % y al 96 %.
- Un coche que ya está en España no paga importación.
- `Listing.roi` es el margen neto entre lo invertido (compra más importación).
- No incluye el coste de tener el dinero parado mientras el coche se vende.

## Precio al contado

Muchos concesionarios españoles publican en AutoScout24 el precio que exige financiar y
escriben el de contado en el texto: en diciembre de 2026 eran 980 de 1.308 anuncios, con
2.000 € de diferencia mediana. Todo se calcula con el de contado
(`app/services/cash_price.py`); el publicado queda en `financed_price` y la web enseña ambos.

- Descubrir el de contado no es un cambio de precio: no crea evento y corrige el precio inicial.
- Si cambia el publicado, se conserva el de contado conocido y se vuelve a leer la ficha.
- Los anuncios repetidos se reconocen por el precio publicado, porque el de contado puede
  no haberse leído aún en todos.
- Hasta leer la ficha no se sabe si el precio es financiado: ese coche no sale como
  oportunidad, pero sí cuenta como comparable.

## Anuncios repetidos

Flexicar, Autohero, OcasionPlus y otras cadenas anuncian cada coche en todas sus
ciudades: en diciembre de 2026 eran 399 de 799 anuncios de Audi A3 en España. El
motor los reconoce por marca, modelo, país, año y kilómetros, con un precio que no
difiera más del 10 % (o idéntico si los kilómetros son redondos). Guarda en
`listings.duplicate_of_id` el anuncio que representa al coche: el activo más
barato. Los coches a estrenar no se distinguen por los kilómetros: con la misma versión,
potencia y precio en el mismo país cuentan una vez. Los demás se conservan, pero no salen en listas ni avisos ni cuentan como
comparables.

También reconoce el mismo coche anunciado en **varios países**. Ahí es más estricto: precio
idéntico, mismos kilómetros (1.000 o más y sin redondear a miles), potencia igual y
combustible compatible. En 5.838 anuncios encontró 5 coches repetidos así. La ficha enlaza
los otros países.

## Tiempo a la venta y bajadas de precio

- Los días a la venta cuentan desde la fecha de publicación del portal
  (`listings.published_at`); si no la da, desde la primera vez que se vio.
- La bajada compara el precio actual con el primero que se vio (`listings.initial_price`),
  no con el que tuviera antes de que lo encontráramos.
- Los dos sirven para ordenar y filtrar. No cambian el valor del coche.

## Qué queda fuera

- Coches con avería, accidente u otro problema grave en el texto del vendedor:
  ni se valoran ni sirven de comparables.
- Un anuncio que lleva más de 90 días sin verse (`MAX_COMPARABLE_AGE`) tampoco sirve de
  comparable, aunque siga en el histórico. Medido el 27 de diciembre de 2026: valorar
  España solo con los anuncios de agosto (casi todos de coches.net) daba un 9,3 % de más;
  al quitarlos, las oportunidades de la muestra pasan de 69 a 51.
- El año, la versión, la potencia y el CO₂ son los del propio anuncio, también en la web
  y en las alertas. El vehículo emparejado solo rellena lo que el anuncio no dice.
- Anuncios cuya descripción no se ha leído: se valoran, pero nunca se muestran
  con margen de importación.
- Precios muy inferiores al mercado (menos del 65 % del valor): se avisa y no cuentan como
  oportunidad. El 28 de diciembre de 2026 eran 44 de 12.643 coches. De los que se leyeron,
  parte tenía una explicación (precio de relleno, siniestro, motor o embrague roto, volante
  a la derecha) y en otros no se veía ninguna. Es un indicio, no una prueba de estafa.
- Coches con 6.000 km o menos: pueden pagar IVA en destino y el coste no lo
  incluye. El margen se muestra con aviso y no llega a la lista de oportunidades.

## Destinos con impuestos

| Destino | Estado |
| --- | --- |
| España | IEDMT estatal por CO₂. Sin dato de CO₂ se usa el tipo máximo |
| Alemania | Sin impuesto de matriculación; solo tasas |
| Francia | Malus por CO₂ y por peso del año de matriculación, con la rebaja por antigüedad. Exige CO₂ y, desde 2022, también peso. Los de 2015 a 2020 quedan sin calcular: falta su baremo |
| Países Bajos | BPM del año de matriculación menos la depreciación por edad. Exige CO₂. Los anteriores a 2015 quedan sin calcular |
| Italia | IPT y tasas por potencia. Orientativo: las cifras vienen del ACI y de prensa, no de la ley |
| Resto | Se muestra el valor de mercado, sin margen |

Estos márgenes por país son brutos: el neto solo se calcula para vender en España.

**Reglas de 2027**: son las vigentes el 27 de diciembre de 2026, sin cambios publicados. Hay
que volver a mirarlas en enero. Los coches matriculados en 2027 quedan sin calcular en Francia
y Países Bajos hasta añadir su baremo. Al pasar el último año revisado
(`LAST_REVIEWED_YEAR`) se siguen usando esas reglas y la ficha lo avisa. Fuentes:
`registration_taxes.py`.

Para añadir un país, crear su entrada en `_RULES` de `import_costs.py` con país
y año. Transporte, inspección, gestión y reparaciones son importes orientativos:
hay que contrastarlos con presupuestos reales.

## Fotos

Dan dos cosas distintas:

- **Avisos de daño** (`DETECTOR_DANOS.md`): sacan al coche de «Solo oportunidades», pero no
  cambian su valor. Con 80 coches avisados el efecto en el precio fue -1,7 % ± 3,9: nada
  que se pueda afirmar.
- **Nota de las fotos** (`photo_value.py`): ajusta el valor como el año o los kilómetros. Con
  menos de 30 anuncios del modelo, con un tope del 25 %. Es una regresión sobre los vectores CLIP de las fotos, entrenada con lo que cada
  anuncio pide de más o de menos frente a sus comparables. Recoge el estado y también el
  acabado y el equipamiento que se ven: no los separa. Si falta la nota, no se ajusta.

Error mediano sobre el precio del anuncio (diciembre de 2026, 2.900 coches), en coches que
no se usaron para entrenar:

| Prueba | Sin fotos | Con fotos | Cambio, IC 95 % |
| --- | --- | --- | --- |
| 1.160 anuncios más nuevos | 9,59 % | 8,78 % | -1,30 a -0,39 |
| De ellos, España | 9,43 % | 8,37 % | -1,58 a -0,54 |
| De ellos, resto | 10,01 % | 9,64 % | -1,29 a +0,46 |
| 1.050 de modelos no vistos | 9,63 % | 9,07 % | -1,09 a -0,06 |

Fuera de España la mejora no está demostrada. Para repetir el entrenamiento:
`backend/scripts/train_photo_value.py`. Al cambiar los pesos se sube `PHOTO_VALUE_VERSION` y
el worker vuelve a puntuar todos los anuncios, activos primero. Los que ya no tienen fotos en
el portal quedan sin nota.

## Precios imposibles

No se enseñan en la web ni valoran a otros; no se borran. La regla está en
`find_impossible_prices` y usa grupos de al menos 8 anuncios:

- Más de diez veces la mediana de su marca y modelo («999.999 €»).
- Menos de la décima parte de la mediana de su modelo y año (cuotas y rellenos). Se
  compara por año para no descartar coches viejos baratos. No se aplica a pujas ni averiados.

Medido el 2027-01-01 sobre 33.233 activos: 16 (8 por arriba y 8 por abajo), ninguno
oportunidad.

## Precio máximo de compra y coches metidos a mano

- La ficha de cada anuncio y `/valorar` calculan cuánto pagar como máximo para ganar lo que se
  pida. La cuenta la hace la web (`OfferCalculator.tsx`) con los importes y tipos de
  `engines/offer.py`.
- `POST /api/v1/valuation` usa el mismo motor que las oportunidades, cargando solo los
  comparables de esa marca y modelo. La generación, la carrocería, el motor y el acabado, que el
  usuario no mete, se toman de lo que tiene la mayoría de los coches parecidos.
- **Perfil de comprador.** El margen neto depende de quién compra. Se calculan los tres y
  `BUYER_PROFILE` (por defecto `particular`) decide cuál se publica; en la web se puede cambiar.
  - `particular`: sin IVA al revender. IRPF sobre la ganancia con la escala del ahorro (19 %
    hasta 6.000 €, 21 % hasta 50.000 €, 23 %, 27 % y 30 %; AEAT, manual del modelo 100 de
    2025), suponiendo que no hay otras ganancias ese año. ITP si compra a un particular: el
    tipo general de su comunidad (se elige en la web; lo publicado usa `BUYER_REGION`, por
    defecto Andalucía). Revender de forma habitual es
    actividad económica y obliga a darse de alta.
  - `professional` (con NIF-IVA) y `professional_no_vat_id`: IVA en la reventa. Si el vendedor
    extranjero es profesional se toma el peor entre REBU y régimen general (DGT V1919-23: si
    factura en general no cabe REBU), porque los anuncios no dicen cuál usa.
  - ITP: Hacienda, «Tributación autonómica. Medidas 2026», capítulo I, y páginas de Madrid,
    Aragón, Andalucía y Murcia. Sin confirmar: Baleares, Navarra, País Vasco, Ceuta y
    Melilla (se usa el 4 %), y que se aplique a un coche comprado fuera.
  - La comunidad también cambia el impuesto de matriculación desde 200 g/km de CO₂ (o sin
    acreditar): 16 % en Asturias, Cataluña, Baleares y C. Valenciana, 15,9 % en Murcia, 15 %
    en Cantabria y 14,75 % en el resto (Hacienda, mismo documento, p. 33).
  - No modelado: cuotas fijas de coches viejos (Aragón, Murcia y otras), 8 % de Andalucía
    por encima de 15 CV fiscales y demás tipos especiales, y la tabla de valores de Hacienda
    como base mínima.
