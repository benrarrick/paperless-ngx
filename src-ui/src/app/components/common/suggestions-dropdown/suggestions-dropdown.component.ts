import { DatePipe } from '@angular/common'
import {
  Component,
  EventEmitter,
  Output,
  ViewChild,
  input,
} from '@angular/core'
import { NgbDropdown, NgbDropdownModule } from '@ng-bootstrap/ng-bootstrap'
import { NgxBootstrapIconsModule } from 'ngx-bootstrap-icons'
import { DocumentSuggestions } from 'src/app/data/document-suggestions'
import { pngxPopperOptions } from 'src/app/utils/popper-options'

@Component({
  selector: 'pngx-suggestions-dropdown',
  imports: [NgbDropdownModule, NgxBootstrapIconsModule, DatePipe],
  templateUrl: './suggestions-dropdown.component.html',
  styleUrl: './suggestions-dropdown.component.scss',
})
export class SuggestionsDropdownComponent {
  public popperOptions = pngxPopperOptions

  @ViewChild('dropdown') dropdown: NgbDropdown
  readonly suggestions = input<DocumentSuggestions>(null)
  readonly aiEnabled = input(false)
  readonly loading = input(false)
  readonly disabled = input(false)

  @Output()
  getSuggestions: EventEmitter<SuggestionsDropdownComponent> =
    new EventEmitter()

  @Output()
  refreshSuggestions: EventEmitter<void> = new EventEmitter()

  @Output()
  addTag: EventEmitter<string> = new EventEmitter()

  @Output()
  addDocumentType: EventEmitter<string> = new EventEmitter()

  @Output()
  addCorrespondent: EventEmitter<string> = new EventEmitter()

  public clickSuggest(): void {
    if (
      this.disabled() ||
      this.loading() ||
      (this.suggestions() && !this.aiEnabled())
    ) {
      return
    }

    if (!this.suggestions()) {
      this.getSuggestions.emit(this)
    } else {
      // The AI snapshot's status can change server-side (e.g. overnight)
      // while this page stays open, so reopening re-checks it rather than
      // trusting the cached result. Toggle immediately for instant
      // feedback; the dropdown re-renders live once the fresh result
      // arrives, since it's bound to the same suggestions() signal.
      this.dropdown?.toggle()
      this.getSuggestions.emit(this)
    }
  }

  public clickGenerateFresh(): void {
    if (this.disabled() || this.loading()) {
      return
    }
    this.refreshSuggestions.emit()
  }

  get hasStoredAnalysis(): boolean {
    return !!this.suggestions()?.analysis_status
  }

  get isStale(): boolean {
    return this.suggestions()?.analysis_status === 'stale'
  }

  get analysisStatusLabel(): string {
    switch (this.suggestions()?.analysis_status) {
      case 'pending':
        return $localize`Queued for tonight's AI analysis`
      case 'processing':
        return $localize`AI analysis is currently running`
      case 'ready':
        return $localize`Generated overnight`
      case 'stale':
        return $localize`Outdated — will be refreshed tonight`
      case 'failed':
        return $localize`Last attempt failed — will retry tonight`
      default:
        return ''
    }
  }

  get showSuggestionMetadata(): boolean {
    return (
      !this.aiEnabled() ||
      ['ready', 'stale'].includes(this.suggestions()?.analysis_status)
    )
  }

  get totalSuggestions(): number {
    return (
      this.suggestions()?.suggested_correspondents?.length +
        this.suggestions()?.suggested_tags?.length +
        this.suggestions()?.suggested_document_types?.length || 0
    )
  }
}
