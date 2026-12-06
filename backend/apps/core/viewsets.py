from rest_framework import viewsets


class NoDeleteViewSet(viewsets.ModelViewSet):
    # Rows are made inactive (active=false), never deleted, so old batches and orders keep their links.
    http_method_names = ["get", "post", "patch", "head", "options"]
