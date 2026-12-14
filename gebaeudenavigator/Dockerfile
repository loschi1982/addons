# Gebäudenavigator – zweistufig:
#  1. LibreDWG aus dem Quelltext bauen (für Alpine nicht als Paket verfügbar),
#     nur das Programm dwg2dxf wird übernommen.
#  2. Laufzeit: Alpine 3.20 (Python 3.12) + FastAPI.
# Basis bewusst fest (kein BUILD_FROM): der Supervisor übergibt sonst sein eigenes
# ghcr.io/home-assistant/base:latest, und HA liefe auf einem anderen Image als die CI.

# ---------------------------------------------------------------------------
FROM alpine:3.20 AS libredwg
ARG LIBREDWG_VERSION=0.15
ARG LIBREDWG_SHA256=fa24ad4798fcb68ac3432bc6658f037a58d094bde764fa2ca32d86a25266b48d
RUN apk add --no-cache build-base curl xz linux-headers pkgconf
RUN curl -fsSL -o /tmp/libredwg.tar.xz \
        "https://github.com/LibreDWG/libredwg/releases/download/${LIBREDWG_VERSION}/libredwg-${LIBREDWG_VERSION}.tar.xz" \
 && echo "${LIBREDWG_SHA256}  /tmp/libredwg.tar.xz" | sha256sum -c - \
 && mkdir /src && tar -xJf /tmp/libredwg.tar.xz -C /src --strip-components=1
WORKDIR /src
RUN ./configure --disable-bindings --disable-python --disable-docs --disable-shared \
        --enable-static --disable-werror CFLAGS="-O2" \
 && make -j"$(nproc)" -C src \
 && make -j"$(nproc)" -C programs dwg2dxf \
 && strip programs/dwg2dxf \
 && ./programs/dwg2dxf --version

# ---------------------------------------------------------------------------
FROM alpine:3.20
# font-dejavu: Schrift für die Legenden-Bilder (Texte werden zu Pfaden, ezdxf fällt auf DejaVu Sans zurück)
RUN apk add --no-cache python3 py3-pip py3-numpy font-dejavu
COPY --from=libredwg /src/programs/dwg2dxf /usr/local/bin/dwg2dxf

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip3 install --break-system-packages --no-cache-dir -r /app/requirements.txt

COPY app/ /app/app/
COPY run.sh /run.sh
# CRLF -> LF absichern (Checkout unter Windows) und ausführbar machen
RUN sed -i 's/\r$//' /run.sh && chmod +x /run.sh \
 && python3 -c "import ezdxf, numpy, segno, fastapi; print('ezdxf', ezdxf.__version__)" \
 && python3 -c "from ezdxf.fonts import fonts; assert fonts.font_manager.has_font('DejaVuSansCondensed.ttf'), 'Schrift fehlt'" \
 && dwg2dxf --version

CMD ["/run.sh"]
