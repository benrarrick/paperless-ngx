import { ComponentFixture, TestBed } from '@angular/core/testing'
import { NgbDropdownModule } from '@ng-bootstrap/ng-bootstrap'
import { NgxBootstrapIconsModule, allIcons } from 'ngx-bootstrap-icons'
import { SuggestionsDropdownComponent } from './suggestions-dropdown.component'

describe('SuggestionsDropdownComponent', () => {
  let component: SuggestionsDropdownComponent
  let fixture: ComponentFixture<SuggestionsDropdownComponent>

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [
        NgbDropdownModule,
        NgxBootstrapIconsModule.pick(allIcons),
        SuggestionsDropdownComponent,
      ],
      providers: [],
    })
    fixture = TestBed.createComponent(SuggestionsDropdownComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
  })

  it('should calculate totalSuggestions', () => {
    fixture.componentRef.setInput('suggestions', {
      suggested_correspondents: ['John Doe'],
      suggested_tags: ['Tag1', 'Tag2'],
      suggested_document_types: ['Type1'],
    })
    expect(component.totalSuggestions).toBe(4)
  })

  it('should emit getSuggestions when clickSuggest is called and suggestions are null', () => {
    jest.spyOn(component.getSuggestions, 'emit')
    fixture.componentRef.setInput('suggestions', null)
    component.clickSuggest()
    expect(component.getSuggestions.emit).toHaveBeenCalled()
  })

  it('should not emit getSuggestions when disabled', () => {
    jest.spyOn(component.getSuggestions, 'emit')
    fixture.componentRef.setInput('disabled', true)
    fixture.componentRef.setInput('suggestions', null)
    fixture.detectChanges()

    component.clickSuggest()

    expect(component.getSuggestions.emit).not.toHaveBeenCalled()
    expect(fixture.nativeElement.querySelector('button').disabled).toBeTruthy()
  })

  it('should toggle dropdown when clickSuggest is called and suggestions are not null', () => {
    fixture.componentRef.setInput('aiEnabled', true)
    fixture.detectChanges()
    fixture.componentRef.setInput('suggestions', {
      suggested_correspondents: [],
      suggested_tags: [],
      suggested_document_types: [],
    })
    component.clickSuggest()
    expect(component.dropdown.open).toBeTruthy()
  })

  it('should re-check suggestions with the server when reopening an AI-enabled dropdown that already has a result', () => {
    jest.spyOn(component.getSuggestions, 'emit')
    fixture.componentRef.setInput('aiEnabled', true)
    fixture.detectChanges()
    fixture.componentRef.setInput('suggestions', { analysis_status: 'pending' })

    component.clickSuggest()

    expect(component.getSuggestions.emit).toHaveBeenCalledWith(component)
    expect(component.dropdown.open).toBeTruthy()
  })

  it('should not re-check suggestions when reopening a non-AI dropdown that already has a result', () => {
    jest.spyOn(component.getSuggestions, 'emit')
    fixture.componentRef.setInput('aiEnabled', false)
    fixture.componentRef.setInput('suggestions', { suggested_tags: [] })
    fixture.detectChanges()

    component.clickSuggest()

    expect(component.getSuggestions.emit).not.toHaveBeenCalled()
  })

  it('should emit refreshSuggestions when clickGenerateFresh is called', () => {
    jest.spyOn(component.refreshSuggestions, 'emit')
    component.clickGenerateFresh()
    expect(component.refreshSuggestions.emit).toHaveBeenCalled()
  })

  it('should not emit refreshSuggestions when disabled or loading', () => {
    jest.spyOn(component.refreshSuggestions, 'emit')
    fixture.componentRef.setInput('disabled', true)
    component.clickGenerateFresh()
    expect(component.refreshSuggestions.emit).not.toHaveBeenCalled()
  })

  it('should report hasStoredAnalysis and isStale based on analysis_status', () => {
    fixture.componentRef.setInput('suggestions', { analysis_status: 'ready' })
    expect(component.hasStoredAnalysis).toBeTruthy()
    expect(component.isStale).toBeFalsy()

    fixture.componentRef.setInput('suggestions', { analysis_status: 'stale' })
    expect(component.hasStoredAnalysis).toBeTruthy()
    expect(component.isStale).toBeTruthy()

    fixture.componentRef.setInput('suggestions', null)
    expect(component.hasStoredAnalysis).toBeFalsy()
  })

  it('should only show suggestion metadata for AI results that are ready or stale', () => {
    fixture.componentRef.setInput('aiEnabled', true)

    fixture.componentRef.setInput('suggestions', { analysis_status: 'pending' })
    expect(component.showSuggestionMetadata).toBeFalsy()

    fixture.componentRef.setInput('suggestions', { analysis_status: 'ready' })
    expect(component.showSuggestionMetadata).toBeTruthy()

    fixture.componentRef.setInput('aiEnabled', false)
    fixture.componentRef.setInput('suggestions', {
      suggested_tags: ['tag1'],
    })
    expect(component.showSuggestionMetadata).toBeTruthy()
  })
})
