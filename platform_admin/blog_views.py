from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from blog.models import Article
from .decorators import platform_staff_required


class ArticleForm(forms.ModelForm):
    class Meta:
        model = Article
        fields = ("title", "slug", "category", "author", "excerpt", "body", "cover",
                  "cover_alt", "seo_title", "meta_description", "published")
        widgets = {
            "body": forms.Textarea(attrs={"rows": 14}),
            "excerpt": forms.Textarea(attrs={"rows": 3}),
            "meta_description": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slug"].disabled = bool(self.instance.published_at)
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                "form-check-input" if isinstance(field, forms.BooleanField) else "form-control"
            )

    def clean_cover(self):
        image = self.cleaned_data["cover"]
        if "cover" in self.files and image:
            if image.size > 5 * 1024 * 1024 or image.image.format not in {"JPEG", "PNG", "WEBP"}:
                raise forms.ValidationError("تصویر JPG، PNG یا WebP تا ۵ مگابایت انتخاب کنید.")
        return image


@platform_staff_required
def article_list(request):
    return render(request, "platform_admin/articles.html", {
        "articles": Article.objects.order_by("-updated_at"),
    })


@platform_staff_required
@require_http_methods(["GET", "POST"])
def article_edit(request, pk=None):
    article = get_object_or_404(Article, pk=pk) if pk else Article()
    form = ArticleForm(request.POST if request.method == "POST" else None, request.FILES, instance=article)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "مقاله منتشر شد." if article.published else "پیش‌نویس ذخیره شد.")
        return redirect("platform_admin:article_list")
    return render(request, "platform_admin/articles.html", {"form": form})
