from django.urls import path

from . import views
from . import views_tienda
from . import views_legal
from . import views_lunas
from . import feed

urlpatterns = [
	#Leave as empty string for base url
	path('', views.home, name="home"),
	path('home/', views.home, name="home"),
	path('lentes-oftalmicos/', views.lentes_oftalmicos, name="lentes_oftalmicos"),

    path('lentes-de-sol/', views.lentes_de_sol, name="lentes_de_sol"),

    path('lentes-de-contacto/', views.lentes_de_contacto, name="lentes_de_contacto"),

    path('liquidacion/', views.liquidacion, name="liquidacion"),

	path('legal/', views.legal, name="legal"),   # Términos y condiciones
    path('cambios-y-devoluciones/', views_legal.cambios_devoluciones, name="cambios_devoluciones"),
    path('politica-de-privacidad/', views_legal.politica_privacidad, name="politica_privacidad"),
    path('politica-de-cookies/', views_legal.politica_cookies, name="politica_cookies"),
    path('libro-de-reclamaciones/', views_legal.libro_reclamaciones, name="libro_reclamaciones"),
    path('libro-de-reclamaciones/hoja/<uuid:codigo>/', views_legal.reclamo_enviado, name="reclamo_enviado"),
    path('nosotros/', views.nosotros, name="nosotros"),


    #CEO
    path('lentes-oftalmicos/<slug:slug>/', views.producto_detalle, name='producto_detalle'),
    path('lentes-de-sol/<slug:slug>/', views.producto_detalle, name='producto_detalle'),
    path('lentes-de-contacto/<slug:slug>/', views.producto_detalle, name='producto_detalle'),
    path('detalle/<slug:slug>/', views.producto_detalle, name='producto_detalle'),

   #---------oftalmicos---------
    path(
        'lentes-oftalmicos/genero/<slug:valor>/',
        views.lentes_categoria,
        name='lentes_categoria'
    ),

    path(
        'lentes-oftalmicos/forma/<slug:valor>/',
        views.lentes_forma,
        name='lentes_forma'
    ),

    path(
        'lentes-oftalmicos/marca/<slug:valor>/',
        views.lentes_marca,
        name='lentes_marca'
    ),

        path(
        'lentes-oftalmicos/talla/<slug:valor>/',
        views.lentes_talla,
        name='lentes_talla'
    ),

   #---------Solares---------
    path(
        'lentes-de-sol/genero/<slug:valor>/',
        views.gafas_genero,
        name='gafas_genero'
    ),

    path(
        'lentes-de-sol/forma/<slug:valor>/',
        views.gafas_forma,
        name='gafass_forma'
    ),

    path(
        'lentes-de-sol/marca/<slug:valor>/',
        views.gafas_marca,
        name='gafas_marca'
    ),

    path(
        'lentes-de-sol/talla/<slug:valor>/',
        views.gafas_talla,
        name='gafas_talla'
    ),

   #---------Contacto---------
    path(
        'lentes-de-contacto/marca/<slug:valor>/',
        views.lentes_marca_contacto,
        name='lentes_marca_contacto'
    ),

    path(
        'lentes-de-contacto/uso/<slug:valor>/',
        views.lentes_uso_contacto,
        name='lentes_uso_contacto'
    ),

    path(
        'lentes-de-contacto/condicion/<slug:valor>/',
        views.lentes_condicion_contacto,
        name='lentes_condicion_contacto'
    ),
    
    path("buscar/", views.buscar_productos, name="buscar_productos"),
    path("autocomplete-productos/", views.autocomplete_productos, name="autocomplete_productos"),

    # ---------- Carrito y pago ----------
    path("lunas/", views_lunas.lunas_catalogo, name="lunas_catalogo"),
    path("lunas/<int:pk>/", views_lunas.luna_detalle, name="luna_detalle"),
    path("carrito/", views_tienda.carrito, name="carrito"),
    path("carrito/agregar/", views_tienda.carrito_agregar, name="carrito_agregar"),
    path("carrito/actualizar/<str:linea_id>/", views_tienda.carrito_actualizar, name="carrito_actualizar"),
    path("carrito/eliminar/<str:linea_id>/", views_tienda.carrito_eliminar, name="carrito_eliminar"),
    path("checkout/", views_tienda.checkout, name="checkout"),
    path("pago/<uuid:codigo>/", views_tienda.pago, name="pago"),
    path("pago/<uuid:codigo>/cargo/", views_tienda.pago_cargo, name="pago_cargo"),
    path("pedido/<uuid:codigo>/", views_tienda.pedido_confirmado, name="pedido_confirmado"),

    # Catálogo para anuncios (Meta, Google, TikTok)
    path("feed/productos.csv", feed.feed_productos, name="feed_productos"),



]