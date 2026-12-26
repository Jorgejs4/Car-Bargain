# Modelos de mercado: local, europeo e importación

Código: `backend/app/engines/valuation.py`, `import_costs.py` y `repairs.py`.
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
Su precio se lleva al año, kilometraje y potencia del coche valorado. Hacen
falta al menos 3; con 5 o más muy parecidos la confianza es alta. Sin ellos no
se da valor.

Son precios de anuncio. No equivalen a precios de venta cerrada.

## Margen de la compraventa

El objetivo es comprar en Europa o en España y vender en España. Toda la
aplicación (orden, filtros, tarjetas y avisos) usa la misma cuenta,
`Listing.margin`:

    margen = venta estimada en España - compra - importación

- La venta es **prudente**: el precio que mejora a dos de cada tres coches
  parecidos en España, con las reparaciones descontadas. Exige 8 comparables
  (`MIN_SALE_COMPARABLES`); con menos, no hay margen.
- Motivo (diciembre de 2026, 386 Audi A3 españoles): con menos de 8 comparables
  y la mediana, el margen anunciado era casi el doble del real. Al ordenar por
  margen suben los coches más sobrevalorados, no los mejores.
- Para reunir comparables, `scrape.autoscout24_spain` busca a fondo en España
  (40 páginas, 2 modelos por turno, 5 s entre páginas) y guarda un anuncio por
  coche. Un 403 detiene la búsqueda.
- Un coche que ya está en España no paga importación.
- `Listing.roi` es el margen entre lo invertido (compra más importación).
- No incluye los impuestos de la reventa, la garantía ni el tiempo en venta.

## Anuncios repetidos

Flexicar, Autohero, OcasionPlus y otras cadenas anuncian cada coche en todas sus
ciudades: en diciembre de 2026 eran 399 de 799 anuncios de Audi A3 en España. El
motor los reconoce por marca, modelo, país, año y kilómetros, con un precio que no
difiera más del 10 % (o idéntico si los kilómetros son redondos). Guarda en
`listings.duplicate_of_id` el anuncio que representa al coche: el activo más
barato. Los demás se conservan, pero no salen en listas ni avisos ni cuentan como
comparables.

## Qué queda fuera

- Coches con avería, accidente u otro problema grave en el texto del vendedor:
  ni se valoran ni sirven de comparables.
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
| Resto | Se muestra el valor de mercado, sin margen |

Para añadir un país, crear su entrada en `_RULES` de `import_costs.py` con país
y año. Transporte, inspección, gestión y reparaciones son importes orientativos:
hay que contrastarlos con presupuestos reales.

## Fotos

CLIP clasifica cada foto como exterior, interior u otra, y busca en el exterior
abolladuras, roces, óxido y cristales rotos, y en el interior tapicería dañada,
desgaste y suciedad. Es una señal de apoyo. Está comprobado que apenas da falsas
alarmas en coches normales; **no está medido cuántos daños reales se le
escapan**. Para eso hacen falta fotos etiquetadas de coches dañados.
