/**
 * StEP1: Privacy.  Route: /privacy  (public, no sign-in)
 *
 * Same rules as the About page: plain English, no em dashes, nothing that
 * isn't true of the app as it is. If the app starts collecting something
 * new, or stops, this page changes in the same commit.
 *
 * The hosting sentences come from HOSTING in lib/site.ts so they can be
 * corrected in one place at launch.
 */
import type { Metadata } from "next";
import { CONTENT_OFFSET, Hero, Paragraphs, ProsePage, Section } from "@/components/prose";
import { CONTACT_EMAIL, CONTACT_MAILTO, HOSTING, PRIVACY_LAST_UPDATED, SOURCES } from "@/lib/site";

export const metadata: Metadata = {
  title: "Privacy",
  description: "What StEP1 collects, where it lives, who can see it, and how to delete it.",
};

const link = "text-[var(--accent-text)] underline underline-offset-2";

function Items({ children }: { children: React.ReactNode }) {
  return (
    <ul className="m-0 max-w-[62ch] list-disc space-y-2 pl-5 marker:text-[var(--ink-3)]">{children}</ul>
  );
}

export default function PrivacyPage() {
  return (
    <ProsePage here="Privacy">
      <Hero title={<>What StEP1 keeps about you, and what it doesn&apos;t.</>}>
        You are trusting this site with your resume. Here is exactly what that
        means, in about two minutes.
      </Hero>

      <Section label="What is collected">
        <Items>
          <li>Your email address, and a hash of your password. The password itself is never stored.</li>
          <li>
            What you enter on your profile: school, major, minor, degree level,
            graduation year, whether you want internships or new grad roles, the
            terms you want, the locations you prefer, and your ranked fields of
            interest.
          </li>
          <li>Your resume: the file, plus the text and the skills read from it.</li>
          <li>
            If you use tailoring: your base resume (the version you edit here)
            and every tailored resume you save.
          </li>
          <li>
            What you do here: the postings you save, the applications you track,
            the events and notes on each one, and any review you send.
          </li>
        </Items>
      </Section>

      <Section label="What is not">
        <Paragraphs>
          <p>
            No analytics, no tracking, no ads, and no cookies. When you sign in, a
            sign-in token is kept in your browser&apos;s local storage so you stay
            signed in. Signing out removes it.
          </p>
          <p>
            Nothing is sold. Nothing is shared with anyone, except the one case
            described under Tailored resumes below.
          </p>
        </Paragraphs>
      </Section>

      <Section label="Where it lives">
        <p className="m-0 max-w-[62ch]" data-testid="hosting">
          {HOSTING.site} {HOSTING.resumes} {HOSTING.database}
        </p>
      </Section>

      <Section label="Who can see it">
        <p className="m-0 max-w-[62ch]">
          I can. I&apos;m Aggrey Narh and I run the site. Nobody else can.
        </p>
      </Section>

      <Section label="How matching works">
        <p className="m-0 max-w-[62ch]">
          Every score comes from a fixed rule: a weighted sum of how a posting
          lines up with your ranked fields, your skills, your locations and your
          terms, and how recently it was posted. It is not a model trained on
          your data, and your data is not used to train anything.
        </p>
      </Section>

      <Section label="Tailored resumes">
        <p className="m-0 max-w-[62ch]" data-testid="privacy-tailoring">
          When you ask for a tailored resume, your base resume and the job
          posting are sent to an AI model run on Amazon Bedrock, which drafts it.
          That text is not used to train models. Tailored resumes you save are
          stored with your account and deleted with it, along with your base
          resume. Nothing is sent unless you ask for a tailored resume.
        </p>
      </Section>

      <Section label="Where listings come from">
        <p className="m-0 max-w-[62ch]">
          Listings come from community-maintained lists on GitHub:{" "}
          {SOURCES.map((src, i) => (
            <span key={src.url}>
              <a className={link} href={src.url} target="_blank" rel="noreferrer">
                {src.name}
              </a>
              {i < SOURCES.length - 2 ? ", " : i === SOURCES.length - 2 ? " and " : ""}
            </span>
          ))}
          . Every listing links to the original posting, and that is where you
          apply. StEP1 never applies for you.
        </p>
      </Section>

      <Section label="How to delete everything">
        <Paragraphs>
          <p>
            Go to Profile, then Delete my account. That removes your account, your
            resume file, your base and saved resumes and all of your history
            immediately.
          </p>
          <p>
            Or email me and I will do it for you:{" "}
            <a className={link} href={CONTACT_MAILTO}>
              {CONTACT_EMAIL}
            </a>
            . The same address works for any question about this page.
          </p>
        </Paragraphs>
      </Section>

      <p className={`font-ui mt-[52px] border-t border-[var(--line)] pt-5 text-[0.76rem] text-[var(--ink-3)] lg:mt-20 ${CONTENT_OFFSET}`}>
        Last updated {PRIVACY_LAST_UPDATED}.
      </p>
    </ProsePage>
  );
}
