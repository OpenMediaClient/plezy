#include "my_application.h"

#include <flutter_linux/flutter_linux.h>
#include <gdk/gdk.h>
#ifdef GDK_WINDOWING_WAYLAND
#include <gdk/gdkwayland.h>
#endif

#include "flutter/generated_plugin_registrant.h"
#include "mpv/mpv_plugin.h"

// On Wayland the mpv video plane is a wl_subsurface stacked *below* this
// window's surface, so the window needs an alpha channel for it to show
// through. Harmless when the plane is unavailable: the Flutter UI paints
// opaque anyway, and X11 sessions refuse video at initialize by design.
static void enable_video_plane_transparency(GtkWindow* window, FlView* view) {
#ifdef GDK_WINDOWING_WAYLAND
  GdkDisplay* display = gtk_widget_get_display(GTK_WIDGET(window));
  if (!GDK_IS_WAYLAND_DISPLAY(display)) return;

  GdkScreen* screen = gtk_widget_get_screen(GTK_WIDGET(window));
  GdkVisual* visual = gdk_screen_get_rgba_visual(screen);
  if (visual == nullptr) {
    // The plane is stacked *below* the toplevel, so without an alpha channel it
    // is occluded by an opaque Flutter surface and the video area goes blank
    // with everything else working. GDK's Wayland backend always offers an ARGB
    // visual, so this is not expected - say so rather than fail silently, since
    // the symptom on its own points nowhere near here.
    g_warning("MPV video plane: no RGBA visual; the video plane would be hidden behind an opaque window");
    return;
  }

  gtk_widget_set_visual(GTK_WIDGET(window), visual);
  gtk_widget_set_app_paintable(GTK_WIDGET(window), TRUE);

  // The RGBA visual only reaches the compositor if Flutter stops filling the frame too: fl_view clears to this
  // colour every frame, so any opaque value would paint over the subsurface whatever the visual says.
  GdkRGBA transparent = {0.0, 0.0, 0.0, 0.0};
  fl_view_set_background_color(view, &transparent);
#else
  (void)window;
  (void)view;
#endif
}

struct _MyApplication {
  GtkApplication parent_instance;
  char** dart_entrypoint_arguments;
  FlView* flutter_view;
  FlMethodChannel* deep_link_channel;
  gchar* pending_deep_link;
  gboolean deep_links_ready;
};

G_DEFINE_TYPE(MyApplication, my_application, GTK_TYPE_APPLICATION)

static void deep_link_method_call(FlMethodChannel*, FlMethodCall* call, gpointer data) {
  MyApplication* self = MY_APPLICATION(data);
  if (g_strcmp0(fl_method_call_get_name(call), "getInitialLink") != 0) {
    fl_method_call_respond_not_implemented(call, nullptr);
    return;
  }

  // Dart installs its onLink handler before requesting the launch URL.
  self->deep_links_ready = TRUE;
  g_autofree gchar* link = g_steal_pointer(&self->pending_deep_link);
  g_autoptr(FlValue) result = link ? fl_value_new_string(link) : fl_value_new_null();
  fl_method_call_respond_success(call, result, nullptr);
}

static void receive_deep_link(MyApplication* self, const gchar* link) {
  if (!self->deep_links_ready) {
    g_free(self->pending_deep_link);
    self->pending_deep_link = g_strdup(link);
    return;
  }

  g_autoptr(FlValue) arguments = fl_value_new_map();
  fl_value_set_string_take(arguments, "url", fl_value_new_string(link));
  fl_method_channel_invoke_method(self->deep_link_channel, "onLink", arguments, nullptr, nullptr, nullptr);
}

// Implements GApplication::activate.
static void my_application_activate(GApplication* application) {
  MyApplication* self = MY_APPLICATION(application);
  if (GList* windows = gtk_application_get_windows(GTK_APPLICATION(application))) {
    gtk_window_present(GTK_WINDOW(windows->data));
    return;
  }
  GtkWindow* window = GTK_WINDOW(gtk_application_window_new(GTK_APPLICATION(application)));

  // Default to traditional titlebar. Set GTK_CSD=1 to use a header bar.
  gboolean use_header_bar = FALSE;
  const gchar* gtk_csd = g_getenv("GTK_CSD");
  if (gtk_csd != nullptr && g_strcmp0(gtk_csd, "1") == 0) {
    use_header_bar = TRUE;
  }
  if (use_header_bar) {
    GtkHeaderBar* header_bar = GTK_HEADER_BAR(gtk_header_bar_new());
    gtk_widget_show(GTK_WIDGET(header_bar));
    gtk_header_bar_set_title(header_bar, "Plezy");
    gtk_header_bar_set_show_close_button(header_bar, TRUE);
    gtk_window_set_titlebar(window, GTK_WIDGET(header_bar));
  } else {
    gtk_window_set_title(window, "Plezy");
  }

  gtk_window_set_default_size(window, 1280, 720);

  g_autoptr(FlDartProject) project = fl_dart_project_new();
  fl_dart_project_set_dart_entrypoint_arguments(project, self->dart_entrypoint_arguments);

  self->flutter_view = fl_view_new(project);
  enable_video_plane_transparency(window, self->flutter_view);
  gtk_widget_show(GTK_WIDGET(self->flutter_view));
  gtk_container_add(GTK_CONTAINER(window), GTK_WIDGET(self->flutter_view));

  // Register Flutter plugins.
  fl_register_plugins(FL_PLUGIN_REGISTRY(self->flutter_view));

  g_autoptr(FlStandardMethodCodec) codec = fl_standard_method_codec_new();
  self->deep_link_channel = fl_method_channel_new(
      fl_engine_get_binary_messenger(fl_view_get_engine(self->flutter_view)), "com.plezy/deep_link",
      FL_METHOD_CODEC(codec));
  fl_method_channel_set_method_call_handler(self->deep_link_channel, deep_link_method_call, self, nullptr);

  // Register the MPV plugin. Video goes to the native Wayland plane; there is no other path, so a session that
  // cannot host one is refused by name rather than played into nothing.
  FlPluginRegistrar* registrar =
      fl_plugin_registry_get_registrar_for_plugin(FL_PLUGIN_REGISTRY(self->flutter_view), "MpvPlugin");
  mpv_plugin_register_with_registrar(registrar);

  // Register the dedicated audio-only MPV core for music playback (no
  // video or GL work at all).
  FlPluginRegistrar* audio_registrar =
      fl_plugin_registry_get_registrar_for_plugin(FL_PLUGIN_REGISTRY(self->flutter_view), "MpvAudioPlugin");
  mpv_audio_plugin_register_with_registrar(audio_registrar);

  gtk_widget_show(GTK_WIDGET(window));
  gtk_widget_grab_focus(GTK_WIDGET(self->flutter_view));
}

// Runs in the primary process even when a desktop handler launches Plezy again.
static int my_application_command_line(GApplication* application, GApplicationCommandLine* command_line) {
  MyApplication* self = MY_APPLICATION(application);
  g_auto(GStrv) arguments = g_application_command_line_get_arguments(command_line, nullptr);
  const gchar* link = nullptr;
  constexpr char kScheme[] = "plezy://";
  for (gchar** argument = arguments + 1; *argument; ++argument) {
    if (g_ascii_strncasecmp(*argument, kScheme, sizeof(kScheme) - 1) == 0) link = *argument;
  }
  if (link) receive_deep_link(self, link);
  if (!self->flutter_view) self->dart_entrypoint_arguments = g_strdupv(arguments + 1);
  g_application_activate(application);
  return 0;
}

// Implements GApplication::startup.
static void my_application_startup(GApplication* application) {
  G_APPLICATION_CLASS(my_application_parent_class)->startup(application);
}

// Implements GApplication::shutdown.
static void my_application_shutdown(GApplication* application) {
  G_APPLICATION_CLASS(my_application_parent_class)->shutdown(application);
}

// Implements GObject::dispose.
static void my_application_dispose(GObject* object) {
  MyApplication* self = MY_APPLICATION(object);
  g_clear_object(&self->deep_link_channel);
  g_clear_pointer(&self->pending_deep_link, g_free);
  g_clear_pointer(&self->dart_entrypoint_arguments, g_strfreev);
  G_OBJECT_CLASS(my_application_parent_class)->dispose(object);
}

static void my_application_class_init(MyApplicationClass* klass) {
  G_APPLICATION_CLASS(klass)->activate = my_application_activate;
  G_APPLICATION_CLASS(klass)->command_line = my_application_command_line;
  G_APPLICATION_CLASS(klass)->startup = my_application_startup;
  G_APPLICATION_CLASS(klass)->shutdown = my_application_shutdown;
  G_OBJECT_CLASS(klass)->dispose = my_application_dispose;
}

static void my_application_init(MyApplication* self) { self->flutter_view = nullptr; }

MyApplication* my_application_new() {
  g_set_prgname(APPLICATION_ID);

  return MY_APPLICATION(g_object_new(
      my_application_get_type(), "application-id", APPLICATION_ID, "flags", G_APPLICATION_HANDLES_COMMAND_LINE,
      nullptr));
}
