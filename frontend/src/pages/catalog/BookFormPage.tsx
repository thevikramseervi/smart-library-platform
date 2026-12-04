import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { useState } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { getApiErrorMessage } from "@/lib/apiError";
import { appToast } from "@/lib/toast";
import { REFERENCE_DATA_STALE_TIME } from "@/lib/queryClient";
import {
  createBook,
  getBook,
  listAuthors,
  listCategories,
  listLanguages,
  listPublishers,
  updateBook,
} from "@/services/catalog";
import { uploadDigitalResource } from "@/services/catalog/digital-resources";
import {
  CatalogPageHeader,
  FormSelect,
  FormTextarea,
  MultiSelectList,
} from "@/pages/catalog/components/CatalogShared";

export function BookFormPage() {
  const { id } = useParams<{ id: string }>();
  const isEdit = Boolean(id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [title, setTitle] = useState("");
  const [isbn, setIsbn] = useState("");
  const [publisherId, setPublisherId] = useState("");
  const [languageId, setLanguageId] = useState("");
  const [edition, setEdition] = useState("");
  const [publicationYear, setPublicationYear] = useState("");
  const [description, setDescription] = useState("");
  const [coverImageUrl, setCoverImageUrl] = useState("");
  const [authorIds, setAuthorIds] = useState<string[]>([]);
  const [categoryIds, setCategoryIds] = useState<string[]>([]);
  const [digitalPdf, setDigitalPdf] = useState<File | null>(null);
  const [digitalPdfError, setDigitalPdfError] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const bookQuery = useQuery({
    queryKey: ["books", id],
    queryFn: () => getBook(id!),
    enabled: isEdit,
  });

  const publishersQuery = useQuery({
    queryKey: ["publishers"],
    queryFn: listPublishers,
    staleTime: REFERENCE_DATA_STALE_TIME,
  });

  const languagesQuery = useQuery({
    queryKey: ["languages"],
    queryFn: listLanguages,
    staleTime: REFERENCE_DATA_STALE_TIME,
  });

  const authorsQuery = useQuery({
    queryKey: ["authors"],
    queryFn: listAuthors,
    staleTime: REFERENCE_DATA_STALE_TIME,
  });

  const categoriesQuery = useQuery({
    queryKey: ["categories"],
    queryFn: listCategories,
    staleTime: REFERENCE_DATA_STALE_TIME,
  });

  const [hydratedId, setHydratedId] = useState<string | null>(null);
  if (bookQuery.data && hydratedId !== bookQuery.data.id) {
    const book = bookQuery.data;
    setHydratedId(book.id);
    setTitle(book.title);
    setIsbn(book.isbn ?? "");
    setPublisherId(book.publisher_id);
    setLanguageId(book.language_id);
    setEdition(book.edition ?? "");
    setPublicationYear(book.publication_year?.toString() ?? "");
    setDescription(book.description ?? "");
    setCoverImageUrl(book.cover_image_url ?? "");
    setAuthorIds(book.authors?.map((author) => author.id) ?? []);
    setCategoryIds(book.categories?.map((category) => category.id) ?? []);
  }

  const saveMutation = useMutation({
    mutationFn: async () => {
      const payload = {
        title,
        isbn: isbn || null,
        publisher_id: publisherId,
        language_id: languageId,
        edition: edition || null,
        publication_year: publicationYear ? Number(publicationYear) : null,
        description: description || null,
        cover_image_url: coverImageUrl || null,
        author_ids: authorIds,
        category_ids: categoryIds,
      };
      const book = isEdit ? await updateBook(id!, payload) : await createBook(payload);
      let pdfUploadError: unknown = null;
      if (!isEdit && digitalPdf) {
        try {
          await uploadDigitalResource(book.id, digitalPdf);
        } catch (error) {
          pdfUploadError = error;
        }
      }
      return { book, pdfUploadError };
    },
    onSuccess: ({ book, pdfUploadError }) => {
      if (pdfUploadError) {
        const reason = getApiErrorMessage(pdfUploadError, "Unable to attach the PDF.");
        appToast.error(`Book saved, but the PDF was not attached: ${reason}`);
      } else if (!isEdit && digitalPdf) {
        appToast.success("Book and digital PDF created successfully");
      } else {
        appToast[isEdit ? "updated" : "created"]("Book");
      }
      queryClient.invalidateQueries({ queryKey: ["books"] });
      navigate(`/catalog/books/${book.id}`);
    },
    onError: (error) => {
      if (isAxiosError(error) && typeof error.response?.data?.detail === "string") {
        setErrorMessage(error.response.data.detail);
        return;
      }
      setErrorMessage("Unable to save book.");
    },
  });

  const publisherOptions =
    publishersQuery.data?.map((publisher) => ({
      value: publisher.id,
      label: publisher.name,
    })) ?? [];

  const languageOptions =
    languagesQuery.data?.map((language) => ({
      value: language.id,
      label: `${language.name} (${language.code})`,
    })) ?? [];

  const authorOptions =
    authorsQuery.data?.map((author) => ({
      id: author.id,
      label: author.name,
    })) ?? [];

  const categoryOptions =
    categoriesQuery.data?.map((category) => ({
      id: category.id,
      label: category.name,
    })) ?? [];

  function selectDigitalPdf(file?: File): boolean {
    setDigitalPdfError(null);
    if (!file) {
      setDigitalPdf(null);
      return true;
    }
    if (!file.name.toLowerCase().endsWith(".pdf") || file.type !== "application/pdf") {
      setDigitalPdfError("Choose a PDF file.");
      setDigitalPdf(null);
      return false;
    }
    if (file.size > 25 * 1024 * 1024) {
      setDigitalPdfError("PDF files must be 25 MB or smaller.");
      setDigitalPdf(null);
      return false;
    }
    setDigitalPdf(file);
    return true;
  }

  if (isEdit && bookQuery.data && bookQuery.data.id !== id) {
    return <Navigate to={`/catalog/books/${bookQuery.data.id}/edit`} replace />;
  }

  return (
    <section className="space-y-6">
      <CatalogPageHeader
        title={isEdit ? "Edit book" : "New book"}
        description={isEdit ? "Update book metadata." : "Create a new catalog book."}
      />

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Book details</CardTitle>
        </CardHeader>
        <CardContent>
          {isEdit && bookQuery.isLoading ? (
            <p className="text-sm text-muted-foreground">Loading book...</p>
          ) : (
            <form
              className="space-y-4"
              onSubmit={(event) => {
                event.preventDefault();
                setErrorMessage(null);
                saveMutation.mutate();
              }}
            >
              <div className="space-y-2">
                <Label htmlFor="book-title">Title</Label>
                <Input
                  id="book-title"
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  required
                />
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="book-isbn">ISBN</Label>
                  <Input
                    id="book-isbn"
                    value={isbn}
                    onChange={(event) => setIsbn(event.target.value)}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="book-year">Publication year</Label>
                  <Input
                    id="book-year"
                    type="number"
                    value={publicationYear}
                    onChange={(event) => setPublicationYear(event.target.value)}
                  />
                </div>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <FormSelect
                  id="book-publisher"
                  label="Publisher"
                  value={publisherId}
                  onChange={setPublisherId}
                  options={publisherOptions}
                  required
                />
                <FormSelect
                  id="book-language"
                  label="Language"
                  value={languageId}
                  onChange={setLanguageId}
                  options={languageOptions}
                  required
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="book-edition">Edition</Label>
                <Input
                  id="book-edition"
                  value={edition}
                  onChange={(event) => setEdition(event.target.value)}
                />
              </div>
              <FormTextarea
                id="book-description"
                label="Description"
                value={description}
                onChange={setDescription}
              />
              <div className="space-y-2">
                <Label htmlFor="book-cover">Cover image URL</Label>
                <Input
                  id="book-cover"
                  type="url"
                  value={coverImageUrl}
                  onChange={(event) => setCoverImageUrl(event.target.value)}
                />
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <MultiSelectList
                  label="Authors"
                  options={authorOptions}
                  selectedIds={authorIds}
                  onChange={setAuthorIds}
                />
                <MultiSelectList
                  label="Categories"
                  options={categoryOptions}
                  selectedIds={categoryIds}
                  onChange={setCategoryIds}
                />
              </div>
              {!isEdit ? (
                <div className="space-y-2 rounded-xl border border-border/70 bg-secondary/20 p-4">
                  <Label htmlFor="book-digital-pdf">Digital PDF (optional)</Label>
                  <Input
                    id="book-digital-pdf"
                    type="file"
                    accept="application/pdf,.pdf"
                    disabled={saveMutation.isPending}
                    onChange={(event) => {
                      const isValid = selectDigitalPdf(event.currentTarget.files?.[0]);
                      if (!isValid) event.currentTarget.value = "";
                    }}
                  />
                  <p className="text-xs text-muted-foreground">
                    Attach a PDF for readers to open from the book details. Maximum file size: 25 MB.
                    It will upload after the book is saved.
                  </p>
                  {digitalPdf ? (
                    <p className="text-sm text-muted-foreground">Selected: {digitalPdf.name}</p>
                  ) : null}
                  {digitalPdfError ? (
                    <p role="alert" className="text-sm text-destructive">{digitalPdfError}</p>
                  ) : null}
                </div>
              ) : null}
              {errorMessage ? <p className="text-sm text-destructive">{errorMessage}</p> : null}
              <div className="flex gap-2">
                <Button type="submit" disabled={saveMutation.isPending}>
                  {saveMutation.isPending ? "Saving..." : "Save book"}
                </Button>
                <Button variant="outline" asChild>
                  <Link to={isEdit ? `/catalog/books/${id}` : "/catalog/books"}>Cancel</Link>
                </Button>
              </div>
            </form>
          )}
        </CardContent>
      </Card>
    </section>
  );
}
