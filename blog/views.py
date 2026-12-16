from rest_framework import generics, serializers
from rest_framework.permissions import AllowAny

from .models import Article


class ArticleSummary(serializers.ModelSerializer):
    class Meta:
        model = Article
        fields = ("slug", "title", "category", "tags", "excerpt", "cover", "cover_alt",
                  "published_at", "updated_at", "author", "read_minutes")

    category = serializers.StringRelatedField()
    tags = serializers.StringRelatedField(many=True)
    read_minutes = serializers.SerializerMethodField()

    def get_read_minutes(self, article) -> int:
        return max(1, (len(article.body.split()) + 199) // 200)


class ArticleDetailSerializer(ArticleSummary):
    class Meta(ArticleSummary.Meta):
        fields = ArticleSummary.Meta.fields + ("body", "seo_title", "meta_description")


class PublicArticles:
    authentication_classes = []
    permission_classes = [AllowAny]
    queryset = Article.objects.select_related("category").prefetch_related("tags").filter(published=True, published_at__isnull=False)


class ArticleList(PublicArticles, generics.ListAPIView):
    serializer_class = ArticleSummary
    pagination_class = None


class ArticleDetail(PublicArticles, generics.RetrieveAPIView):
    serializer_class = ArticleDetailSerializer
    lookup_field = "slug"
