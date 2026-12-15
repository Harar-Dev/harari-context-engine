-- Proposal: lexicon reference layer for corpus.harar.dev.
-- Generated with `prisma migrate diff --from-schema-datamodel <before>
-- --to-schema-datamodel <after> --script` against the schema diff in
-- schema.patch.prisma (Prisma 6.19.3). NOT APPLIED.
--
-- Additive only: six enums, six tables, one nullable column and one index on
-- point_events. No existing enum is altered, so this runs as one transaction.
--
-- Apply with the normal deploy tooling, not by hand:
--   npx prisma migrate deploy
--
-- Rollback (only before lexeme_links / review points exist):
--   See the commented block at the end of this file.

-- CreateEnum
CREATE TYPE "LexemePosStatus" AS ENUM ('SINGLE', 'RESOLVED', 'FLAGGED', 'NONE');

-- CreateEnum
CREATE TYPE "LexemeScript" AS ENUM ('LATIN', 'GEEZ', 'ARABIC');

-- CreateEnum
CREATE TYPE "LexemeFormStatus" AS ENUM ('ATTESTED', 'DERIVED');

-- CreateEnum
CREATE TYPE "LexemeLinkStatus" AS ENUM ('SUGGESTED', 'CONFIRMED', 'REJECTED');

-- CreateEnum
CREATE TYPE "LexemeReviewKind" AS ENUM ('POS_CONFLICT', 'SCRIPT_CONFLICT', 'LOW_CONFIDENCE_LINK');

-- CreateEnum
CREATE TYPE "LexemeReviewStatus" AS ENUM ('OPEN', 'IN_REVIEW', 'RESOLVED', 'REJECTED');

-- AlterTable
ALTER TABLE "point_events" ADD COLUMN     "lexeme_review_task_id" TEXT;

-- CreateTable
CREATE TABLE "lexeme_import_batches" (
    "id" TEXT NOT NULL,
    "source_path" TEXT NOT NULL,
    "source_sha256" TEXT NOT NULL,
    "record_count" INTEGER NOT NULL,
    "created_by_user_id" TEXT,
    "started_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "finished_at" TIMESTAMP(3),

    CONSTRAINT "lexeme_import_batches_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "lexemes" (
    "id" TEXT NOT NULL,
    "headword" TEXT NOT NULL,
    "headword_elected" TEXT NOT NULL,
    "headwords" TEXT[],
    "entry_count" INTEGER NOT NULL,
    "sources" TEXT[],
    "pos" TEXT,
    "pos_status" "LexemePosStatus" NOT NULL,
    "script_conflict" BOOLEAN NOT NULL DEFAULT false,
    "concordance" JSONB,
    "lemma_children" JSONB,
    "import_batch_id" TEXT NOT NULL,
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updated_at" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "lexemes_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "lexeme_senses" (
    "id" TEXT NOT NULL,
    "lexeme_id" TEXT NOT NULL,
    "sense_id" TEXT NOT NULL,
    "gloss" TEXT NOT NULL,
    "normalized_gloss" TEXT NOT NULL,
    "member_count" INTEGER NOT NULL,
    "sources" TEXT[],
    "entry_ids" TEXT[],
    "variants" JSONB NOT NULL,
    "adjudication" JSONB,
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "lexeme_senses_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "lexeme_forms" (
    "id" TEXT NOT NULL,
    "lexeme_id" TEXT NOT NULL,
    "script" "LexemeScript" NOT NULL,
    "form" TEXT NOT NULL,
    "status" "LexemeFormStatus" NOT NULL,
    "attestation_count" INTEGER NOT NULL DEFAULT 0,
    "attested" TEXT[],
    "sources" TEXT[],
    "entry_ids" TEXT[],
    "elected" BOOLEAN NOT NULL DEFAULT false,
    "confidence" TEXT,
    "method" TEXT,
    "from_geez" TEXT[],
    "min_share" DOUBLE PRECISION,
    "min_support" INTEGER,
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "lexeme_forms_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "lexeme_links" (
    "id" TEXT NOT NULL,
    "contribution_id" TEXT NOT NULL,
    "lexeme_id" TEXT NOT NULL,
    "lexeme_sense_id" TEXT,
    "confidence" DOUBLE PRECISION,
    "method" TEXT NOT NULL,
    "status" "LexemeLinkStatus" NOT NULL DEFAULT 'SUGGESTED',
    "created_by_user_id" TEXT,
    "reviewed_by_user_id" TEXT,
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updated_at" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "lexeme_links_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "lexeme_review_tasks" (
    "id" TEXT NOT NULL,
    "fingerprint" TEXT NOT NULL,
    "lexeme_id" TEXT NOT NULL,
    "link_id" TEXT,
    "kind" "LexemeReviewKind" NOT NULL,
    "status" "LexemeReviewStatus" NOT NULL DEFAULT 'OPEN',
    "priority" INTEGER NOT NULL DEFAULT 0,
    "reason" TEXT NOT NULL,
    "payload" JSONB NOT NULL,
    "resolution" JSONB,
    "resolved_by_user_id" TEXT,
    "resolved_at" TIMESTAMP(3),
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updated_at" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "lexeme_review_tasks_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE INDEX "lexeme_import_batches_source_sha256_idx" ON "lexeme_import_batches"("source_sha256");

-- CreateIndex
CREATE INDEX "lexemes_headword_idx" ON "lexemes"("headword");

-- CreateIndex
CREATE INDEX "lexemes_pos_status_idx" ON "lexemes"("pos_status");

-- CreateIndex
CREATE INDEX "lexemes_script_conflict_idx" ON "lexemes"("script_conflict");

-- CreateIndex
CREATE INDEX "lexeme_senses_normalized_gloss_idx" ON "lexeme_senses"("normalized_gloss");

-- CreateIndex
CREATE UNIQUE INDEX "lexeme_senses_lexeme_id_sense_id_key" ON "lexeme_senses"("lexeme_id", "sense_id");

-- CreateIndex
CREATE INDEX "lexeme_forms_script_form_idx" ON "lexeme_forms"("script", "form");

-- CreateIndex
CREATE INDEX "lexeme_forms_form_idx" ON "lexeme_forms"("form");

-- CreateIndex
CREATE UNIQUE INDEX "lexeme_forms_lexeme_id_script_form_key" ON "lexeme_forms"("lexeme_id", "script", "form");

-- CreateIndex
CREATE INDEX "lexeme_links_lexeme_id_idx" ON "lexeme_links"("lexeme_id");

-- CreateIndex
CREATE INDEX "lexeme_links_lexeme_sense_id_idx" ON "lexeme_links"("lexeme_sense_id");

-- CreateIndex
CREATE INDEX "lexeme_links_status_confidence_idx" ON "lexeme_links"("status", "confidence");

-- CreateIndex
CREATE UNIQUE INDEX "lexeme_links_contribution_id_lexeme_id_key" ON "lexeme_links"("contribution_id", "lexeme_id");

-- CreateIndex
CREATE UNIQUE INDEX "lexeme_review_tasks_fingerprint_key" ON "lexeme_review_tasks"("fingerprint");

-- CreateIndex
CREATE INDEX "lexeme_review_tasks_status_kind_priority_created_at_idx" ON "lexeme_review_tasks"("status", "kind", "priority", "created_at");

-- CreateIndex
CREATE INDEX "lexeme_review_tasks_lexeme_id_idx" ON "lexeme_review_tasks"("lexeme_id");

-- CreateIndex
CREATE INDEX "lexeme_review_tasks_link_id_idx" ON "lexeme_review_tasks"("link_id");

-- CreateIndex
CREATE INDEX "point_events_lexeme_review_task_id_idx" ON "point_events"("lexeme_review_task_id");

-- AddForeignKey
ALTER TABLE "point_events" ADD CONSTRAINT "point_events_lexeme_review_task_id_fkey" FOREIGN KEY ("lexeme_review_task_id") REFERENCES "lexeme_review_tasks"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_import_batches" ADD CONSTRAINT "lexeme_import_batches_created_by_user_id_fkey" FOREIGN KEY ("created_by_user_id") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexemes" ADD CONSTRAINT "lexemes_import_batch_id_fkey" FOREIGN KEY ("import_batch_id") REFERENCES "lexeme_import_batches"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_senses" ADD CONSTRAINT "lexeme_senses_lexeme_id_fkey" FOREIGN KEY ("lexeme_id") REFERENCES "lexemes"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_forms" ADD CONSTRAINT "lexeme_forms_lexeme_id_fkey" FOREIGN KEY ("lexeme_id") REFERENCES "lexemes"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_links" ADD CONSTRAINT "lexeme_links_contribution_id_fkey" FOREIGN KEY ("contribution_id") REFERENCES "contributions"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_links" ADD CONSTRAINT "lexeme_links_lexeme_id_fkey" FOREIGN KEY ("lexeme_id") REFERENCES "lexemes"("id") ON DELETE RESTRICT ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_links" ADD CONSTRAINT "lexeme_links_lexeme_sense_id_fkey" FOREIGN KEY ("lexeme_sense_id") REFERENCES "lexeme_senses"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_links" ADD CONSTRAINT "lexeme_links_created_by_user_id_fkey" FOREIGN KEY ("created_by_user_id") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_links" ADD CONSTRAINT "lexeme_links_reviewed_by_user_id_fkey" FOREIGN KEY ("reviewed_by_user_id") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_review_tasks" ADD CONSTRAINT "lexeme_review_tasks_lexeme_id_fkey" FOREIGN KEY ("lexeme_id") REFERENCES "lexemes"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_review_tasks" ADD CONSTRAINT "lexeme_review_tasks_link_id_fkey" FOREIGN KEY ("link_id") REFERENCES "lexeme_links"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "lexeme_review_tasks" ADD CONSTRAINT "lexeme_review_tasks_resolved_by_user_id_fkey" FOREIGN KEY ("resolved_by_user_id") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;


-- ---------------------------------------------------------------------------
-- Rollback (manual, only when no community links or review points exist).
-- lexeme_links.lexeme_id is ON DELETE RESTRICT on purpose: this fails rather
-- than deleting linked community work. Export the link/review tables first.
-- ---------------------------------------------------------------------------
-- ALTER TABLE "point_events" DROP CONSTRAINT "point_events_lexeme_review_task_id_fkey";
-- DROP INDEX "point_events_lexeme_review_task_id_idx";
-- ALTER TABLE "point_events" DROP COLUMN "lexeme_review_task_id";
-- DROP TABLE "lexeme_review_tasks";
-- DROP TABLE "lexeme_links";
-- DROP TABLE "lexeme_forms";
-- DROP TABLE "lexeme_senses";
-- DROP TABLE "lexemes";
-- DROP TABLE "lexeme_import_batches";
-- DROP TYPE "LexemeReviewStatus";
-- DROP TYPE "LexemeReviewKind";
-- DROP TYPE "LexemeLinkStatus";
-- DROP TYPE "LexemeFormStatus";
-- DROP TYPE "LexemeScript";
-- DROP TYPE "LexemePosStatus";
