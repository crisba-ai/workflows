# La imagen minima con la que este repo se pasa su propio imagen.yml y, en main, su
# publicar.yml. Sale de "scratch" y no de una imagen base: asi ni envejece ni hay que
# subirla de version.

FROM scratch AS buena
COPY raiz /
USER 65532:65532
CMD ["/nada"]

# La ultima, que se construiria si no llegara la entrada "etapa", no se puede.
FROM scratch AS mala
COPY no-existe /
