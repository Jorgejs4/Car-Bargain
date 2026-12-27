# Modelos de mercado: local, europeo e importación

Código, en `backend/app/engines/`: `valuation.py`, `import_costs.py`, `registration_taxes.py`,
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

Un comparable es del mismo modelo y combustible, con año y potencia parecidos.
Su precio se lleva al año, kilometraje, potencia y nota de fotos del coche valorado. Hacen
falta al menos 3; con 5 o más muy parecidos la confianza es alta. Sin ellos no
se da valor.

Pesan más los comparables cuya versión se escribe parecida, sobre todo si comparten palabras
poco comunes en ese modelo. Así un acabado básico no se valora con los caros, ni una
generación con la siguiente, sin listas escritas a mano. Medido el 27 de diciembre de 2026
con coches ocultos y cinco repartos: en los modelos no usados para ajustarlo, el error
mediano en España baja del 6,0 % al 5,8 %; en los años de cambio de generación del Audi Q5,
Volvo XC60 y BMW X3, del 7,1 % al 6,5 %. En los demás países no cambia. Se probó
antes a aprender el salto de precio de cada año y no mejoraba: en los años de cambio conviven las dos generaciones.

Los portales mezclan híbridos ligeros y enchufables. `scrapers/base/fuel.py` separa los
enchufables por su nombre comercial («TFSI-e», «xDrive30e», «Recharge»...). Se probó a deducir
el combustible de los anuncios parecidos y se equivocaba: tomaba algún 1.4 TSI por diésel.

Son precios de anuncio. No equivalen a precios de venta cerrada.

## Margen de la compraventa

El objetivo es comprar en Europa o en España y vender en España. Toda la
aplicación (orden, filtros, tarjetas y avisos) usa la misma cuenta,
`Listing.net_margin`:

    margen bruto = venta estimada en España - compra - importación
    margen neto  = margen bruto - IVA de la reventa - puesta a punto - garantía - venta

- **Oportunidad**: margen neto de al menos `MIN_NET_MARGIN` (500 € por defecto) y nada
  sospechoso en el anuncio.
- **IVA**: régimen de bienes usados (REBU, Ley 37/1992, arts. 135 a 139). El 21 % va incluido
  en la diferencia entre venta y compra; transporte y trámites no la reducen.
- **Puesta a punto (250 €), reserva de garantía (350 €) y anuncios y cambio de titular
  (150 €)**: importes orientativos, sin medir. Hay que ajustarlos en `resale_costs.py` con
  gastos reales.
- Medido el 27 de diciembre de 2026 con 2.345 anuncios activos: 316 tenían margen bruto
  positivo; 146 de ellos no llegan a 500 € netos. En los 316, el gasto mediano de reventa es
  de 1.081 €.

- La venta es **prudente**: el precio que mejora a dos de cada tres coches
  parecidos en España, con las reparaciones descontadas. Exige 8 comparables
  (`MIN_SALE_COMPARABLES`), 4 de ellos muy parecidos en año y potencia, y que la mitad
  central de sus precios, ya ajustados, no ocupe más del 25 % del valor. Si no, no hay margen.
- Las dos últimas condiciones, medidas el 27 de diciembre de 2026 con coches ocultos: las
  valoraciones que fallan más de un 20 % en España bajan del 7,5 % al 5,9 % y el error mediano,
  del 5,5 % al 5,25 %. A cambio, un 6 % de los coches se queda sin precio de venta.
- Motivo (diciembre de 2026, 386 Audi A3 españoles): con menos de 8 comparables
  y la mediana, el margen anunciado era casi el doble del real. Al ordenar por
  margen suben los coches más sobrevalorados, no los mejores.
- Para reunir comparables, `scrape.autoscout24_spain` busca a fondo en España
  (40 páginas, 3 modelos por turno, 5 s entre páginas) y guarda un anuncio por
  coche. Aparte busca los años con menos de 30 coches, empezando por los más anunciados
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
- Precios muy inferiores al mercado: se avisa y no cuentan como oportunidad.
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
- **Nota de las fotos** (`photo_value.py`): ajusta el precio de los comparables, con un tope
  del 25 %. Es una regresión sobre los vectores CLIP de las fotos, entrenada con lo que cada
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
