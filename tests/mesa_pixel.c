/* Manual EGL smoke test. Run on an isolated guest or a local seat. */
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <stdio.h>

#define CHECK(call) do { \
    if (!(call)) { \
        fprintf(stderr, "Graphics check failed at line %d\n", __LINE__); \
        return 1; \
    } \
} while (0)

int main(void)
{
    const EGLint attrs[] = {
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
        EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_NONE
    };
    const EGLint version[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    const EGLint size[] = { EGL_WIDTH, 2, EGL_HEIGHT, 2, EGL_NONE };
    EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    EGLConfig config;
    EGLint count;
    unsigned char pixel[4] = {0};

    CHECK(display != EGL_NO_DISPLAY);
    CHECK(eglInitialize(display, NULL, NULL));
    CHECK(eglChooseConfig(display, attrs, &config, 1, &count));
    CHECK(count == 1);
    CHECK(eglBindAPI(EGL_OPENGL_ES_API));
    EGLContext ctx = eglCreateContext(display, config, EGL_NO_CONTEXT, version);
    CHECK(ctx != EGL_NO_CONTEXT);
    EGLSurface surface = eglCreatePbufferSurface(display, config, size);
    CHECK(surface != EGL_NO_SURFACE);
    CHECK(eglMakeCurrent(display, surface, surface, ctx));
    glClearColor(1, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glReadPixels(0, 0, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixel);
    CHECK(glGetError() == GL_NO_ERROR);
    CHECK(pixel[0] == 255 && pixel[1] == 0 && pixel[2] == 0);
    printf("RENDERER %s %s\n", glGetString(GL_RENDERER),
           glGetString(GL_VERSION));
    CHECK(eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE,
                         EGL_NO_CONTEXT));
    CHECK(eglDestroySurface(display, surface));
    CHECK(eglDestroyContext(display, ctx));
    CHECK(eglTerminate(display));
    return 0;
}
